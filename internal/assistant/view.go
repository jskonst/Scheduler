package assistant

import (
	"context"
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant/discipline"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/helpers"
	"github.com/J0es1ick/Scheduler/internal/repository"
	"github.com/J0es1ick/Scheduler/internal/scheduleview"

	"github.com/J0es1ick/Scheduler/internal/service"
)

var ordinals = regexp.MustCompile(`(?:^|\s)(перв|втор|трет|четв[её]рт|пят|шест|седьм|восьм|[1-8])(?:[а-яё-]*)\s+(?:пар|занят)`)
var roomQuery = regexp.MustCompile(`(?i)(?:аудитори[ияю]|ауд\.?|кабинет[еа]?)\s*([а-яa-z]?-?\d{2,4}[а-яa-z]?)`)
var fioQuery = regexp.MustCompile(`(?i)(?:расписание\s+(?:преподавателя\s+)?|(?:пары|занятия)\s+у\s+)([а-яё]{3,}(?:\s+[а-яё]\.?\s*[а-яё]\.?)?)$`)

func ordinal(lower string) int {
	m := ordinals.FindStringSubmatch(lower)
	if m == nil {
		return 0
	}
	if n, err := strconv.Atoi(m[1]); err == nil {
		return n
	}
	for i, s := range strings.Fields("перв втор трет четверт пят шест седьм восьм") {
		if strings.ReplaceAll(m[1], "ё", "е") == s {
			return i + 1
		}
	}
	return 0
}

func (t *turn) scheduleReply(ctx context.Context, u domain.University, f map[string]string, personal, support bool) (Result, error) {
	lower := strings.ToLower(t.Text)
	date, explicit := requestDate(strings.TrimPrefix(lower, "/"), t.now)
	if lower == "/tomorrow" {
		date = helpers.NormalizeDate(t.now.AddDate(0, 0, 1))
		explicit = true
	}
	m := t.memory.Day
	if t.memory.University != "" && t.memory.University != u.ID {
		m = DayMemory{}
	}
	nextRequest, continuation := m.FollowUp(t.Text, t.now)
	continuation = continuation && !personal && !support && !contains(lower, "по парам", "покажи расписание")
	if v, err := strconv.Atoi(lower); err == nil && !continuation {
		if v < -7 || v > 7 {
			return say("Это номер группы или аудитории? Уточните запрос."), nil
		}
		date = helpers.NormalizeDate(t.now.AddDate(0, 0, v))
		explicit = true
	}
	if t.Date != "" && !explicit {
		d, err := time.Parse(time.DateOnly, t.Date)
		if err != nil {
			return Result{}, ErrInvalid
		}
		date = d
		explicit = true
	}
	lessonDetail := t.memory.Lesson != "" && m.active(t.now) && !explicit && !personal && !support &&
		(t.Target == "" || t.Target == t.memory.Target) && asksAboutLesson(replyText(t.Text))
	follow := lessonDetail || strings.HasPrefix(lower, "а ") || contains(lower, "здесь", "там ", "её ", "ее ", "эту пару", "к ней", "к нему", "подробнее")
	if !explicit && m.active(t.now) && (follow || f["group"] != "" || personal || support) {
		if d, err := time.Parse(time.DateOnly, m.Date); err == nil {
			date = d
		}
	}
	if !personal && !support && f["subject"] == "" && discipline.Standalone(u.ID, t.Text) {
		f["subject"] = t.Text
	}
	query := DayQuery{}
	recognized := false
	if t.analysis.Origin != nil || t.analysis.Audit != nil {
		continuation = false
	}
	if continuation && !lessonDetail {
		query, recognized = nextRequest.Resolve(t.now, m)
	} else if !lessonDetail && len(t.analysis.Actions) > 0 {
		if req, ok := m.Parse(ctx, cachedParse(t.analysis), t.Text, t.now); ok {
			query, recognized = req.Resolve(t.now, m)
		}
	}
	if t.selected != nil {
		query = DayQuery{Question: t.selected.Question, Group: t.selected.Group}
		recognized = true
	}
	if !recognized && query.Pending != "" && !personal && !support && f["teacher"] == "" {
		next, prompt := m.Clarify(query, t.now)
		t.memory.Day = next
		return say(prompt), nil
	}
	if recognized && !personal && !support {
		if t.analysis.Origin != nil || t.analysis.Audit != nil {
			explicit = false
			f["group"] = query.Group
			f["subject"] = query.Question.Subject
			follow = false
		}
		if !explicit || t.Date == "" && (f["date"] != "" || t.analysis.Tracking != nil || continuation) {
			date = helpers.NormalizeDate(t.now.AddDate(0, 0, query.Offset))
		}
		if f["group"] == "" || t.analysis.Tracking != nil || query.Group != "" && (continuation || t.analysis.Relation == "repair") {
			f["group"] = query.Group
		}
		if t.analysis.Tracking != nil && (t.analysis.Tracking.Group == "reset" || query.Group == "" && m.Group != "") {
			follow = false
		}
	}
	if contains(lower, "чо по парам", "что по парам", "че по парам", "чё по парам") {
		query.Question = Question{}
		recognized = true
	}
	if t.analysis.Conflict != "" && !recognized {
		return say("Вижу разные варианты. Уточните группу и дату."), nil
	}
	group := f["group"]
	if t.Lesson != "" && (personal || support) {
		if groupPattern.MatchString(t.Text) {
			return say("Снимите выбор занятия перед сменой группы."), nil
		}
		group = ""
	}
	if !personal && !support && f["teacher"] == "" && group == "" && !explicit && f["subject"] == "" && query.Question.Subject == "" {
		if match := fioQuery.FindStringSubmatch(strings.Trim(lower, "?!.")); match != nil && !contains(match[1], "сегодня", "завтра", "моей", "недел") {
			f["teacher"] = match[1]
		}
	}
	targets, err := t.schedule.PersonalTargets(ctx, t.acct.Owner)
	if err != nil {
		return Result{}, err
	}
	targetID := t.Target
	if targetID == "" {
		targetID = t.acct.Target
		if (follow || personal || support) && t.memory.University == u.ID && t.memory.Target != "" && !contains(lower, "мою", "мои ", "у меня") {
			targetID = t.memory.Target
		}
	}
	var target domain.PersonalTarget
	if group != "" {
		g, choices, err := t.group(ctx, u.ID, group)
		if err != nil || g == nil {
			if !personal && !support {
				t.offer(u.ID, choices, false, false, false)
			}
			return choices, err
		}
		targetID = g.ID
		target = domain.PersonalTarget{ID: g.ID, UniversityID: u.ID, Name: g.Name, Role: domain.RoleStudent}
	}
	own := false
	for _, item := range targets {
		if item.ID == targetID && item.UniversityID == u.ID {
			target = item
			own = true
			break
		}
	}
	teacher := f["teacher"]
	if teacher == "" && follow && group == "" && !contains(lower, "у меня", "мои ") {
		teacher = t.memory.Teacher
	}
	if teacher != "" && !personal && !support {
		name, choices, err := t.teacher(ctx, u.ID, teacher)
		if err != nil || name == "" {
			t.offer(u.ID, choices, true, false, false)
			return choices, err
		}
		if target.Role != domain.RoleTeacher || target.Name != name {
			own = false
			target = domain.PersonalTarget{Name: name, Role: domain.RoleTeacher, UniversityID: u.ID}
		}
	}
	room := ""
	if t.selected != nil && t.selected.Room != "" {
		room = t.selected.Room
		own = false
		target = domain.PersonalTarget{Name: "Аудитория " + room}
	}
	if match := roomQuery.FindStringSubmatch(lower); match != nil && !personal && !support {
		if contains(lower, "друг", "перенесли", "вместо", "теперь") {
			return say("Изменить аудиторию только у вас или сообщить в поддержку?"), nil
		}
		room = match[1]
		own = false
		target = domain.PersonalTarget{Name: "Аудитория " + room}
	}
	if target.Name == "" {
		return say("Расписание недоступно. Проверьте привязку через /start."), nil
	}
	info := contains(lower, "источник", "обновлял", "актуаль", "подробнее")
	if info {
		fresh, err := repository.NewUniversityRepository(t.DB).GetSourceFreshness(ctx, u.ID)
		if err != nil {
			return Result{}, err
		}
		text := u.Name + " · " + target.Name + "\n" + u.ScheduleURL
		if fresh != nil && fresh.LastSuccess != nil {
			text += "\nОпубликовано " + fresh.LastSuccess.In(t.now.Location()).Format("02.01.2006 15:04")
		} else {
			text += "\nДата публикации неизвестна"
		}
		var attempt *time.Time
		if err = t.DB.GetContext(ctx, &attempt, "SELECT max(last_run_at) FROM data_sources WHERE university_id=$1 AND lifecycle_status='active'", u.ID); err != nil {
			return Result{}, err
		}
		if attempt != nil {
			text += "\nПоследняя попытка " + attempt.In(t.now.Location()).Format("02.01.2006 15:04")
		}
		return say(text), nil
	}
	format := ""
	for _, v := range []string{"png", "ics", "csv", "json"} {
		if contains(lower, v) {
			format = v
		}
	}
	if contains(lower, "для календар", "в календар", "для импорт") {
		format = "ics"
	}
	if format == "" && contains(lower, "экспорт", "файлом", "скачат") {
		return say("Выберите формат файла — PNG, ICS, CSV или JSON."), nil
	}
	days := 1
	if contains(lower, "недел", "/week") {
		days = 7
		if contains(lower, "две", "2 недел") {
			days = 14
		}
		if contains(lower, "следующ", "эту недел") {
			d := (int(t.now.Weekday()) + 6) % 7
			if contains(lower, "следующ") {
				d -= 7
			}
			date = helpers.NormalizeDate(t.now.AddDate(0, 0, -d))
		}
	}
	if contains(lower, "месяц") {
		date = time.Date(date.Year(), date.Month(), 1, 0, 0, 0, 0, time.UTC)
		if contains(lower, "следующ") {
			date = date.AddDate(0, 1, 0)
		}
		days = date.AddDate(0, 1, -1).Day()
	}
	lesson := t.Lesson
	if lesson == "" && (follow || personal || support) && !explicit && t.memory.Target == target.ID {
		lesson = t.memory.Lesson
	}
	index := ordinal(lower)
	if recognized && !personal && !support && (query.Question.LessonAt != "" || index == 1 && query.Question.Kind == "first") {
		index, lesson = 0, ""
	}
	if explicit && index > 0 {
		lesson = ""
	}
	if contains(lower, "другой аудитории", "другой аудит.", "перенесли") && !personal && !support {
		return say("Исправить только у вас или сообщить об ошибке в поддержку?"), nil
	}
	if query.Question.LessonAt == "" && lesson == "" && index == 0 && contains(lower, "здесь", "к ней", "к нему", "её ведёт", "ее ведет") && !explicit && f["subject"] == "" {
		return say("Уточните занятие и дату."), nil
	}
	if personal || support || index > 0 || lesson != "" || t.Lesson != "" {
		if !own {
			return say("Выберите занятие из своего расписания."), nil
		}
		return t.lessonReply(ctx, target, date, lesson, index, f, personal, support)
	}
	if !recognized && f["subject"] == "" && group == "" && teacher == "" && room == "" && !explicit && days == 1 && format == "" && !contains(lower, "расписание", "пары", "парам", "занятия", "/today", "/tomorrow") {
		if t.Surface == "telegram" {
			return Result{}, nil
		}
		return say("Уточните запрос. Например, «Сколько пар завтра?»"), nil
	}
	q := query.Question
	if t.selected != nil {
		days, format = t.selected.Days, t.selected.Format
		m.AwaitSubject = false
	} else if f["subject"] != "" && teacher == "" && f["subject"] != q.Subject {
		q.Subject, q.Catalog = f["subject"], false
	}
	if t.selected == nil && teacher == "" && room == "" && t.analysis.Conflict == "" && t.analysis.Origin == nil && t.analysis.Audit == nil {
		q = m.SubjectHint(q, t.Text, t.now)
		if title := f["dictionary_subject"]; title != "" && q.Kind != "gaps" && q.Kind != "lunch" {
			q.Subject, q.Catalog = title, true
			m.AwaitSubject = false
		}
	}
	until := date.AddDate(0, 0, days-1)
	if days == 1 && q.Specific() && format == "" {
		until = q.Until(date)
	}
	data := map[time.Time][]domain.Lesson{}
	if own {
		var agenda *service.PersonalAgenda
		agenda, err = t.schedule.PersonalAgenda(ctx, t.acct.Owner, target.ID, date, until)
		if err == nil {
			for _, d := range agenda.Days {
				at, _ := time.Parse(time.DateOnly, d.Date)
				for _, item := range d.Lessons {
					if !item.Cancelled {
						data[at] = append(data[at], item.Lesson)
					}
				}
			}
		}
	} else if room != "" {
		data, err = t.schedule.GetScheduleForRoomRange(ctx, u.ID, room, date, until)
	} else if target.Role == domain.RoleTeacher {
		data, err = t.schedule.GetScheduleForTeacherRange(ctx, u.ID, target.Name, date, until)
	} else {
		data, err = t.schedule.GetScheduleForGroupRange(ctx, target.ID, date, until)
	}
	if err != nil {
		return Result{}, err
	}
	if q.Subject != "" {
		names, err := t.schedule.DisciplineNames(ctx, u.ID)
		if err != nil {
			return Result{}, err
		}
		var prompt Result
		var scheduled []string
		if days == 1 && format == "" {
			scheduled = ScheduledSubjects(data, date)
		}
		q, prompt, err = m.VerifySchedule(ctx, t.Parser, t.analysis.Version, t.Text, q, names, scheduled, u.ID)
		if err != nil {
			return Result{}, err
		}
		if prompt.Text != "" {
			t.memory.Day.AwaitSubject = m.AwaitSubject
			if len(prompt.Choices) > 0 {
				pick := &subjectChoice{Question: q, Target: target.ID, Group: group, Teacher: teacher, Room: room, Days: days, Format: format}
				pick.Question.Subject = ""
				t.memory.Choice = &choiceList{Subject: pick, University: u.ID, Surface: t.Surface, Options: prompt.Choices, Date: date.Format(time.DateOnly), Stamp: t.acct.Stamp}
			}
			return prompt, nil
		}
	}
	query.Question = q
	m = m.Repaired(query, t.now)
	heading := u.Name + " · " + target.Name
	t.memory = contextState{University: u.ID, Target: target.ID}
	if !own && target.Role == domain.RoleTeacher {
		t.memory.Teacher = target.Name
	}
	if target.Primary {
		group = ""
	} else if target.Role == domain.RoleStudent {
		group = target.Name
	}
	if q.Catalog {
		heading += " · " + q.Subject
	}
	if days == 1 && format == "" && q.Specific() {
		answer := q.Answer(data, date, t.now, target.Role == domain.RoleTeacher)
		t.memory.Day = m.Continue(answer, group, q, t.now).Observe(t.Text, t.now)
		return say(heading + " · " + answer.Date.Format("02.01.2006") + "\n" + answer.Text), nil
	}
	t.memory.Day = m.Continue(Answer{Date: date}, group, Question{Subject: q.Subject, Catalog: q.Catalog}, t.now).Observe(t.Text, t.now)
	request := scheduleview.Request{University: u.Name, Group: target.Name, From: date, Days: days, ShowGroupNames: target.Role == domain.RoleTeacher || room != ""}
	for i := 0; i < days; i++ {
		d := date.AddDate(0, 0, i)
		lessons := data[d]
		if q.Subject != "" {
			var filtered []domain.Lesson
			for _, l := range lessons {
				if q.MatchesSubject(l.Subject) {
					filtered = append(filtered, l)
				}
			}
			lessons = filtered
		}
		request.Schedule = append(request.Schedule, scheduleview.Day{Date: d, Lessons: lessons})
	}
	if format != "" {
		request.From = time.Date(date.Year(), date.Month(), date.Day(), 0, 0, 0, 0, t.now.Location())
		out, err := export(ctx, request, format)
		out.University = u.ID
		return out, err
	}
	if q.Catalog {
		request.Group += " · " + q.Subject
	}
	out := say(render(request))
	if group != "" || target.Primary && f["group"] != "" {
		if t.acct.Role == "student" && !target.Primary {
			if !own {
				out.Choices = append(out.Choices, "Подписаться "+target.Name)
			}
			out.Choices = append(out.Choices, "Сделать основной "+target.Name)
		}
		out.Choices = append(out.Choices, "Подробнее "+target.Name)
	}
	return out, nil
}

func render(req scheduleview.Request) string {
	var b strings.Builder
	fmt.Fprintf(&b, "%s · %s", req.University, req.Group)
	for _, day := range req.Schedule {
		fmt.Fprintf(&b, "\n\n%s", day.Date.Format("02.01.2006"))
		if len(day.Lessons) == 0 {
			b.WriteString("\nЗанятий нет.")
		}
		for _, l := range day.Lessons {
			who := l.Teacher
			if req.ShowGroupNames {
				who = l.GroupName
			}
			fmt.Fprintf(&b, "\n%.5s–%.5s · %s", l.TimeStart, l.TimeEnd, l.Subject)
			for _, v := range []string{l.Room, who} {
				if v != "" {
					b.WriteString(" · " + v)
				}
			}
		}
	}
	return b.String()
}

func export(ctx context.Context, r scheduleview.Request, format string) (Result, error) {
	result := say("Ваше расписание · " + strings.ToUpper(format))
	for i := 0; i < r.Days; {
		part := r
		part.From = r.From.AddDate(0, 0, i)
		part.Days = r.Days - i
		if format == "png" {
			part.Days = min(7, part.Days)
		}
		part.Schedule = r.Schedule[i : i+part.Days]
		var data []byte
		var err error
		switch format {
		case "png":
			data, err = scheduleview.RenderPNGContext(ctx, part)
		case "json":
			data, err = scheduleview.RenderJSON(part)
		case "csv":
			data, err = scheduleview.RenderCSV(part)
		case "ics":
			data, err = scheduleview.RenderICS(part)
		default:
			return Result{}, ErrInvalid
		}
		if err != nil {
			return Result{}, err
		}
		result.Files = append(result.Files, File{Name: "scheduler-" + part.From.Format(time.DateOnly) + "." + format, Data: data})
		i += part.Days
	}
	return result, nil
}
