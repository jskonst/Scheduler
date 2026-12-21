package maxbot

import (
	"context"
	"fmt"
	"strconv"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/repository"
	"github.com/J0es1ick/Scheduler/internal/service"
	"github.com/J0es1ick/Scheduler/internal/service/catalog"
)

type option struct{ ID, Name string }
type profile struct {
	Stage, University, Role string
	Target                  option
	Choices                 []option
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
		*p = profile{}
		return "Профиль удалён. Начать заново — /start", nil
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
			rows, err := groups.FindActiveByName(ctx, u.ID, input)
			if err != nil {
				return "", err
			}
			for _, g := range rows {
				if g.UniversityID == u.ID {
					choices = append(choices, option{g.ID, g.Name})
				}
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
	date := time.Now().In(zone)
	if input == "/tomorrow" || strings.EqualFold(input, "завтра") {
		date = date.AddDate(0, 0, 1)
	}
	var lessons []domain.Lesson
	if p.Role == "teacher" {
		lessons, err = schedule.GetScheduleForTeacher(ctx, u.ID, p.Target.Name, date)
	} else {
		g, err := groups.GetActiveGroupByID(ctx, p.Target.ID)
		if err != nil {
			return "", err
		}
		if g == nil || g.UniversityID != u.ID {
			return "Группа недоступна. Выберите другую — /change", nil
		}
		lessons, err = schedule.GetScheduleForGroup(ctx, p.Target.ID, date)
		if err != nil {
			return "", err
		}
	}
	return dayText(u.Name, p, date, lessons), err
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
	return text + "\n\n/today — сегодня\n/tomorrow — завтра\n/change — сменить расписание\n/reset — удалить профиль"
}
