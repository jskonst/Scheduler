package maxbot

import (
	"context"
	"fmt"
	"strconv"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/helpers"
	"github.com/J0es1ick/Scheduler/internal/repository"
	"github.com/J0es1ick/Scheduler/internal/service"
	"github.com/J0es1ick/Scheduler/internal/service/catalog"
)

type option struct{ ID, Name string }
type profile struct {
	Stage, University, Role string
	Target                  option
	Choices                 []option
	LastDay                 assistant.DayMemory `json:",omitzero"`
}

func (p *profile) menu(stage, title string, choices []option) string {
	p.Stage = stage
	p.Choices = nil
	text := title
	for i, c := range choices {
		line := fmt.Sprintf("\n%d. %s", i+1, c.Name)
		if len([]rune(text+line)) > 3800 {
			break
		}
		text += line
		p.Choices = append(p.Choices, c)
	}
	return text
}

func (p *profile) pick(input string) option {
	n, err := strconv.Atoi(input)
	if err == nil && n > 0 && n <= len(p.Choices) {
		return p.Choices[n-1]
	}
	return option{}
}

func (b *Bot) reply(ctx context.Context, p *profile, input string) (string, error) {
	input = strings.TrimSpace(input)
	if input == "/reset" {
		return "Управление аккаунтом — /account", nil
	}
	db := b.scope.DB
	universities := catalog.NewUniversityService(repository.NewUniversityRepository(db))
	universities.Scope = b.scope
	list, err := universities.GetAll(ctx)
	if err != nil {
		return "", err
	}
	if len(list) == 0 {
		return "Пока нет доступных вузов. Попробуйте позже — /start", nil
	}
	selection := p.pick(input)
	if p.Stage == "university" {
		p.University = selection.ID
	}
	var u domain.University
	var choices []option
	for _, item := range list {
		if item.ID == p.University {
			u = item
		}
		choices = append(choices, option{item.ID, item.Name})
	}
	if u.ID == "" || input == "/change" || (input == "/start" && p.Stage != "ready") {
		*p = profile{}
		return p.menu("university", "Выберите вуз. Пришлите его номер.", choices), nil
	}
	if p.Stage == "university" {
		return p.menu("role", u.Name+" · Выберите роль по номеру.", []option{{"student", "Студент"}, {"teacher", "Преподаватель"}}), nil
	}
	if p.Stage == "role" {
		if selection.ID == "" {
			return "Пришлите 1 для студента или 2 для преподавателя.", nil
		}
		p.Role = selection.ID
		p.Stage = "search"
		p.Choices = nil
		if p.Role == "teacher" {
			return "Введите фамилию или ФИО преподавателя.", nil
		}
		return "Введите название группы.", nil
	}
	groups := repository.NewGroupRepository(db)
	schedule := service.NewScheduleService(repository.NewLessonRepository(db), repository.NewSemesterRepository(db), groups)
	schedule.Scope = b.scope
	if p.Stage == "choice" && selection.ID != "" {
		input = "/today"
		p.Stage = "ready"
		p.Target = selection
		p.Choices = nil
	}
	if p.Stage != "ready" {
		choices = nil
		if p.Role == "teacher" {
			names, err := schedule.FindTeachers(ctx, u.ID, input)
			if err != nil {
				return "", err
			}
			for _, name := range names {
				choices = append(choices, option{name, name})
			}
		} else {
			group, rows, err := catalog.LookupGroup(ctx, groups, u.ID, input)
			if err != nil {
				return "", err
			}
			if group != nil {
				choices = append(choices, option{group.ID, group.Name})
			}
			for _, g := range rows {
				choices = append(choices, option{g.ID, g.Name})
			}
		}
		if len(choices) == 0 {
			p.Stage = "search"
			p.Choices = nil
			return "Совпадений нет. Уточните запрос или выберите другой вуз — /change", nil
		}
		return p.menu("choice", "Подтвердите выбор номером или уточните запрос.", choices), nil
	}
	zone, err := time.LoadLocation(u.Timezone)
	if err != nil {
		return "У вуза не настроен часовой пояс. Сменить вуз — /change", nil
	}
	now := time.Now().In(zone)
	previous := p.LastDay
	day, ok := b.requestedDay(ctx, input, now, previous)
	if !ok {
		memory, prompt := previous.Clarify(day, now)
		p.LastDay = memory
		return prompt, nil
	}
	date := now.AddDate(0, 0, day.Offset)
	view, notice, err := groupView(ctx, groups, *p, day.Group)
	if err != nil || notice != "" {
		return notice, err
	}
	if day.Question.Subject != "" {
		names, err := schedule.DisciplineNames(ctx, u.ID)
		if err != nil {
			return "", err
		}
		q, prompt, err := assistant.CheckSubject(ctx, b.Assistant, "", input, day.Question, names)
		if err != nil || prompt.Text != "" {
			return prompt.Text, err
		}
		day.Question = q
	}
	days, err := dayLessons(ctx, schedule, groups, view, date, day.Question.Until(date))
	if err != nil {
		return "", err
	}
	if days == nil {
		return "Расписание недоступно. Выберите другое — /change", nil
	}
	previous = previous.Repaired(day, now)
	group := ""
	if day.Group != "" && (p.Role != "student" || p.Target.ID != view.Target.ID) {
		group = view.Target.Name
	}
	if day.Question.Specific() {
		answer := day.Question.Answer(days, date, now, view.Role == "teacher")
		p.LastDay = previous.Continue(answer, group, day.Question, now).Observe(input, now)
		return u.Name + " · " + view.Target.Name + " · " + answer.Date.Format("02.01.2006") + "\n" + answer.Text + "\n\n/today — сегодня\n/tomorrow — завтра", nil
	}
	if b.Assistant != nil {
		p.LastDay = previous.Continue(assistant.Answer{Date: date}, group, day.Question, now).Observe(input, now)
	}
	return dayText(u.Name, &view, date, days[helpers.NormalizeDate(date)]), nil
}

func dayLessons(ctx context.Context, schedule *service.ScheduleService, groups *repository.GroupRepository, view profile, from, to time.Time) (map[time.Time][]domain.Lesson, error) {
	if view.Role == "teacher" {
		return schedule.GetScheduleForTeacherRange(ctx, view.University, view.Target.Name, from, to)
	}
	g, err := groups.GetActiveGroupByID(ctx, view.Target.ID)
	if err != nil || g == nil || g.UniversityID != view.University {
		return nil, err
	}
	return schedule.GetScheduleForGroupRange(ctx, view.Target.ID, from, to)
}

func dayText(university string, p *profile, date time.Time, lessons []domain.Lesson) string {
	text := university + " · " + p.Target.Name + " · " + date.Format("02.01.2006")
	if len(lessons) == 0 {
		text += "\nЗанятий нет."
	}
	for _, l := range lessons {
		who := l.Teacher
		if p.Role == "teacher" {
			who = l.GroupName
		}
		line := fmt.Sprintf("\n\n%.5s–%.5s  %s", l.TimeStart, l.TimeEnd, l.Subject)
		for _, detail := range []string{who, l.Room} {
			if detail != "" {
				line += " · " + detail
			}
		}
		if l.Subgroup > 0 {
			line += fmt.Sprintf(" · подгруппа %d", l.Subgroup)
		}
		if len([]rune(text+line)) > 3900 {
			text += "\n…"
			break
		}
		text += line
	}
	return text + "\n\n/today — сегодня\n/tomorrow — завтра\n/change — сменить расписание\n/account — управление аккаунтом"
}
