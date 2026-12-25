package assistant

import (
	"context"
	"fmt"
	"time"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/repository"
)

type subjectChoice struct {
	Question                             Question
	Target, Group, Teacher, Room, Format string
	Days                                 int
}

type choiceList struct {
	Subject                          *subjectChoice `json:",omitempty"`
	University, Surface, Date, Stamp string
	Teacher, Primary, Subscribe      bool
	Options                          []string
}

func numbered(text string, options []string) Result {
	for i, v := range options {
		text += fmt.Sprintf("\n%d. %s", i+1, v)
	}
	return Result{Text: text, Choices: options}
}

func (t *turn) offer(u string, r Result, teacher, primary, subscribe bool) {
	if len(r.Choices) == 0 {
		return
	}
	date, _ := requestDate(t.Text, t.now)
	t.memory = contextState{University: u, Choice: &choiceList{University: u, Surface: t.Surface, Teacher: teacher, Primary: primary, Subscribe: subscribe, Options: r.Choices, Date: date.Format(time.DateOnly), Stamp: t.acct.Stamp}}
}

func (t *turn) choose(ctx context.Context, c choiceList, index int) (Result, error) {
	if c.Stamp != t.acct.Stamp {
		return say("Профиль изменился. Повторите поиск."), nil
	}
	ok, err := t.scope.Allows(ctx, c.University)
	if err != nil {
		return Result{}, err
	}
	if !ok {
		return say(restricted), nil
	}
	var u domain.University
	if err = t.DB.QueryRowContext(ctx, "SELECT id,name,timezone FROM universities WHERE id=$1 AND is_active", c.University).Scan(&u.ID, &u.Name, &u.Timezone); err != nil {
		return Result{}, err
	}
	loc, err := time.LoadLocation(u.Timezone)
	if err != nil {
		return Result{}, err
	}
	t.now = t.now.In(loc)
	name := c.Options[index]
	if pick := c.Subject; pick != nil {
		t.selected = pick
		pick.Question.Subject, pick.Question.Catalog = name, true
		t.Target, t.Date, t.Text = pick.Target, c.Date, "покажи расписание"
		return t.scheduleReply(ctx, u, map[string]string{"group": pick.Group, "teacher": pick.Teacher}, false, false)
	}
	key := "group"
	p := &proposal{University: u.ID, Primary: c.Primary}
	if c.Teacher {
		key = "teacher"
		match, _, err := t.teacher(ctx, u.ID, name)
		if err != nil {
			return Result{}, err
		}
		if match != name {
			return say("Список преподавателей изменился. Повторите поиск."), nil
		}
		p.Teacher = name
		p.Summary = "Преподаватель · " + name + " · " + u.Name
		p.Publication, err = repository.NewPersonalScheduleRepository(t.DB).PublicationRevision(ctx, u.ID)
		if err != nil {
			return Result{}, err
		}
	} else {
		group, _, err := t.group(ctx, u.ID, name)
		if err != nil {
			return Result{}, err
		}
		if group == nil || group.Name != name {
			return say("Группа больше не найдена. Повторите поиск."), nil
		}
		p.Group = group.ID
		p.Summary = "Основная группа студента " + name + " · " + u.Name
		if c.Subscribe {
			p.Summary = "Подписка на группу " + name + " · " + u.Name
		}
	}
	if c.Primary || c.Subscribe {
		return t.propose(p, true), nil
	}
	t.Date = c.Date
	t.Text = "покажи расписание"
	return t.scheduleReply(ctx, u, map[string]string{key: name}, false, false)
}
