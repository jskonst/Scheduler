package assistant

import (
	"context"
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/helpers"
	"github.com/J0es1ick/Scheduler/internal/repository"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
	"github.com/J0es1ick/Scheduler/internal/service/catalog"
)

const restricted = "Расписание вашего вуза временно недоступно в этом мессенджере. Сохранённые данные останутся в профиле."
const intro = "Привет! Я Scheduler AI. Могу найти пары, настроить напоминания или изменить личное расписание. Попробуйте «Что завтра?», «Присылай расписание в 07:00» или «Отмени вторую пару завтра»."

var groupPattern = regexp.MustCompile(`(?i)(?:^|[^\pL\d])((?:[\pL]{1,6}[-/]\d{1,5}[\pL]?|\d{1,3}[-/ ]\d{2,5}[\pL]?))(?:$|[^\pL\d])`)
var timePattern = regexp.MustCompile(`(?:^|[^\d])(\d{1,2}:\d\d)(?:[^\d]|$)`)
var minutesPattern = regexp.MustCompile(`(?i)(\d{1,3})\s*мин`)
var subgroupPattern = regexp.MustCompile(`подгрупп[ауы]?\s*(\d{1,2})`)
var refusal = regexp.MustCompile(`(?:^|[^\pL])(не|нет|отмена|передумал[аи]?|никогда|запрещаю|нельзя)(?:[^\pL]|$)`)

func useDialogueHistory(lower, modelContext string) bool {
	if modelContext != "free" || contains(lower, "преподавател", "присылай", "я студент", "я препод", "напоминай", "переведи", "отмени", "запиши", "поддержк") {
		return false
	}
	if contains(lower, "смени") && !contains(lower, "смени предмет", "смени дисциплин", "смени фильтр") {
		return false
	}
	if contains(lower, "фильтр", "по этому предмет", "по этому же предмет", "по этой дисциплин", "по этой же дисциплин", "по тому же предмет", "по той же дисциплин", "смени предмет", "смени дисциплин") {
		return true
	}
	if contains(lower, "по парам") {
		return false
	}
	return !contains(lower, "расписание ", "покажи расписание") ||
		contains(lower, "у них", "для них", "им ", "ребят", "этот день", "тот же", "этот предмет", "по нему", "по ней", "предыдущ", "прежн")
}

func contains(s string, words ...string) bool {
	for _, w := range words {
		if strings.Contains(s, w) {
			return true
		}
	}
	return false
}

type cachedParse Analysis

func (a cachedParse) Parse(context.Context, Request) (Analysis, error) { return Analysis(a), nil }

func (t *turn) respond(ctx context.Context) (Result, error) {
	lower := strings.ToLower(t.Text)
	choice := t.memory.Choice
	t.memory.Choice = nil
	command := strings.Trim(lower, "!?. ")
	switch command {
	case "начать заново", "сбросить контекст", "/new":
		t.reset = true
		return say("Контекст сброшен. Личные данные не изменились."), nil
	case "отмена", "отменить", "нет", "/cancel":
		t.memory.Day.AwaitSubject = false
		return say("Отменено. Ничего не изменилось."), nil
	case "да", "подтверждаю", "подтвердить":
		return t.confirm(ctx)
	case "привет", "приветик", "здравствуй", "здравствуйте", "хай", "ку", "здарова", "добрый день", "что ты умеешь", "помощь", "/ai":
		return say(intro), nil
	case "спасибо", "спс", "благодарю":
		return say("Пожалуйста!"), nil
	case "отключить обучение", "помогать улучшать scheduler ai":
		on := command != "отключить обучение"
		summary := "Участие отключено. Примеры удалены из следующих обучений. Веса действующей модели сохраняются."
		if on {
			summary = "Проверяющие увидят очищенные запросы вроде «сколько пар завтра». Мы отбираем проблемные запросы и до 1% успешных. Для отзыва напишите «Отключить обучение». Удалим примеры из будущих обучений. Обученные веса сохранятся."
		}
		return t.propose(&proposal{Consent: &on, Summary: summary}, on), nil
	case "конфиденциальность", "/privacy":
		status := "выключено"
		if t.acct.Consent {
			status = "включено"
		}
		return Result{Text: "Участие в обучении Scheduler AI " + status + ".", Choices: []string{"Помогать улучшать Scheduler AI", "Отключить обучение"}}, nil
	}
	if !t.acct.Enabled && !strings.HasPrefix(lower, "/") && !(len(strings.Fields(lower)) == 1 && searchtext.LooksLikeGroup(t.Text)) {
		return Result{}, nil
	}
	if strings.HasPrefix(lower, "/") && lower != "/today" && lower != "/tomorrow" && lower != "/week" {
		return Result{}, nil
	}
	if looksSensitive(lower) {
		return say("Не отправляйте коды и контактные данные в чат. Для управления доступом откройте настройки аккаунта."), nil
	}
	if outsideTimetable(t.Text) {
		return say("Могу проверить расписание, найти перерыв или подсказать, когда закончатся занятия."), nil
	}
	if t.acct.Enabled && choice != nil && choice.Surface == t.Surface && t.Lesson == "" && (t.Target == "" || choice.Subject != nil && choice.Subject.Target == t.Target) {
		n, err := strconv.Atoi(lower)
		if err != nil {
			for i, name := range choice.Options {
				if strings.EqualFold(name, t.Text) {
					n = i + 1
					break
				}
			}
		}
		if n > 0 && n <= len(choice.Options) {
			return t.choose(ctx, *choice, n-1)
		}
	}
	if t.pending != nil && t.pending.Support != "" && strings.HasPrefix(lower, "исправь описание ") {
		if ok, err := t.scope.Allows(ctx, t.pending.University); err != nil {
			return Result{}, err
		} else if !ok {
			return say(restricted), nil
		}
		heading, _, _ := strings.Cut(t.pending.Support, "\n")
		text := strings.TrimSpace(string([]rune(t.Text)[len([]rune("исправь описание ")):]))
		if text == "" || t.pending.Stamp != t.acct.Stamp {
			return say("Составьте обращение заново."), nil
		}
		t.pending.Support = heading + "\n" + text
		t.pending.Summary = "Отправить в поддержку?\n" + t.pending.Support
		return t.propose(t.pending, true), nil
	}
	universities := catalog.NewUniversityService(repository.NewUniversityRepository(t.DB))
	universities.Scope = t.scope
	list, err := universities.GetAll(ctx)
	if err != nil {
		return Result{}, err
	}
	var aliases []dictionaryEntry
	if err = t.DB.SelectContext(ctx, &aliases, `SELECT alias,value,kind,'' AS university FROM ai_dictionary
		UNION ALL SELECT alias,value,'subject',university_id FROM ai_subject_aliases ORDER BY alias,university`); err != nil {
		return Result{}, err
	}
	var u domain.University
	uid := t.acct.University
	if uid == "" && len(list) == 1 {
		uid = list[0].ID
	}
	if t.memory.University != "" && t.memory.University != uid {
		if ok, err := t.scope.Allows(ctx, t.memory.University); err != nil {
			return Result{}, err
		} else if !ok {
			t.memory = contextState{}
			return say(restricted), nil
		}
	}
	if t.Target != "" {
		targets, err := t.schedule.PersonalTargets(ctx, t.acct.Owner)
		if err != nil {
			return Result{}, err
		}
		uid = ""
		for _, target := range targets {
			if target.ID == t.Target {
				uid = target.UniversityID
			}
		}
		if uid == "" {
			return say(restricted), nil
		}
	}
	for _, item := range list {
		if item.ID == uid {
			u = item
		}
	}
	if uid != "" && u.ID == "" {
		message := restricted
		if t.channel == "max" && !strings.HasPrefix(t.acct.Owner, "max:") {
			var available bool
			if err = t.DB.GetContext(ctx, &available, "SELECT EXISTS(SELECT 1 FROM messenger_catalog WHERE university_id=$1 AND channel='telegram')", uid); err != nil {
				return Result{}, err
			}
			if available {
				message = "Расписание вашего вуза временно недоступно в MAX. Вы можете продолжить в Telegram."
			}
		}
		return say(message), nil
	}
	if u.ID != "" {
		if loc, err := time.LoadLocation(u.Timezone); err == nil {
			t.now = t.now.In(loc)
		} else {
			return Result{}, err
		}
	}
	memory := t.memory.Day
	fields := map[string]string{}
	intents := map[string]bool{}
	setup := t.acct.Target == ""
	modelContext := "free"
	if setup {
		modelContext = "setup"
	} else if t.Lesson != "" {
		modelContext = "lesson"
	}
	exactGroup := false
	if match := groupPattern.FindStringSubmatch(t.Text); match != nil && match[1] == t.Text {
		exactGroup = true
	}
	cardAction := strings.HasPrefix(lower, "сделать основной ") || strings.HasPrefix(lower, "подписаться ") || strings.HasPrefix(lower, "подробнее ")
	if t.acct.Enabled && !cardAction && !exactGroup && !contains(lower, "сообщи об ошибке", "напиши в поддержку", "сообщить об ошибке", "отправь в поддержку", "создай обращение") && t.Parser != nil && len(strings.Fields(lower)) >= 2 && !strings.HasPrefix(lower, "/") {
		h := memory.history(t.now)
		if h != nil {
			h.Evidence = memory.evidence(t.Text, t.now)
		}
		if !useDialogueHistory(lower, modelContext) {
			h = nil
		}
		a, err := t.Parser.Parse(ctx, Request{Text: t.Text, Context: modelContext, History: h})
		if err != nil || !a.valid([]rune(t.Text)) {
			return say("Распознавание временно недоступно. Ничего не сохранено. Используйте меню или /today."), nil
		}
		t.analysis = a
		if a.Review == "clarify" {
			return say(reviewPrompt), nil
		}
		if a.Confidence >= minConfidence {
			for _, act := range a.Actions {
				intents[act.Intent] = true
				for _, slot := range act.Slots {
					if a.Conflict != "" {
						continue
					}
					if _, ok := fields[slot.Name]; ok {
						if h != nil && len(a.Actions) == 1 && act.Intent == "schedule" {
							if _, alternatives := memory.alternatives(t.Text, []rune(t.Text), a); alternatives {
								delete(fields, slot.Name)
								continue
							}
						}
						return say("Уточните один вариант для каждого параметра."), nil
					}
					fields[slot.Name] = string([]rune(t.Text)[slot.Start:slot.End])
				}
			}
		}
	}
	explicitUniversity := dictionaryMatch(aliases, lower, "university", "")
	if explicitUniversity == "" {
		explicitUniversity = fields["university"]
	}
	for _, item := range list {
		if strings.Contains(" "+searchtext.TokenKey(lower)+" ", " "+searchtext.TokenKey(item.Name)+" ") {
			explicitUniversity = item.ID
		}
	}
	if explicitUniversity != "" {
		u = domain.University{}
		for _, item := range list {
			if resolveUniversity("", explicitUniversity, []University{{ID: item.ID, Aliases: []string{item.Name, item.FullName}}}) != "" {
				if u.ID != "" {
					return say("Уточните название вуза."), nil
				}
				u = item
			}
		}
	}
	if u.ID == "" {
		return say("Уточните вуз, роль и группу или ФИО. Доступные вузы можно выбрать через /start."), nil
	}
	loc, err := time.LoadLocation(u.Timezone)
	if err != nil {
		return Result{}, err
	}
	t.now = t.now.In(loc)
	if t.analysis.Origin != nil || t.analysis.Audit != nil {
		if t.memory.University != "" && t.memory.University != u.ID {
			return say(ClarifyDay), nil
		}
		return t.scheduleReply(ctx, u, fields, false, false)
	}
	if m := groupPattern.FindStringSubmatch(t.Text); m != nil && t.analysis.Relation != "repair" && t.analysis.Conflict == "" {
		fields["group"] = m[1]
	}
	if exactGroup || searchtext.LooksLikeGroup(t.Text) && len(strings.Fields(t.Text)) == 1 && !strings.ContainsAny(t.Text, ":.") {
		fields["group"] = t.Text
	}
	if cardAction {
		for _, prefix := range []string{"сделать основной ", "подписаться ", "подробнее "} {
			if strings.HasPrefix(lower, prefix) {
				fields["group"] = strings.TrimSpace(strings.TrimPrefix(lower, prefix))
			}
		}
	}
	binding := contains(lower, "смени групп", "сменить групп", "переведи меня", "поменяй групп", "сделай основн", "сделать основн", "привяж", "я студент", "я преподавател", "я препод", "зарегистрир", "моя группа", "я из групп", "смени роль", "сменить роль", "я учусь")
	subscribe := strings.HasPrefix(lower, "подписаться") || strings.HasPrefix(lower, "подпиши меня")
	if !t.acct.Enabled && (binding || subscribe || setup) {
		return say("Scheduler AI выключен. Для изменения профиля используйте /start."), nil
	}
	if setup && fields["group"] != "" && !contains(lower, "покажи", "расписание", "сколько") {
		binding = true
	}
	daily := contains(lower, "присылай", "присылать", "ежеднев", "каждый день", "отправляй", "рассылку") && contains(lower, "включ", "пришли", "присыл", "шли", "отправляй", "установ", "выключ", "отключ", "настрой", "постав", "смени", "поменяй")
	remind := contains(lower, "напомни", "напоминай", "напоминан") && contains(lower, "напомни", "напоминай", "выключ", "включ", "постав", "отключ", "установ", "настрой")
	personal := contains(strings.ReplaceAll(lower, "сними фильтр", ""), "отмени ", "измени ", "поставь ", "замени ", "перенеси ", "запиши ", "добавь ", "отметь ", "удали ", "сними ", "верни ", "исправь ", "выполнил", "срок ", "задачи ", "задания ", "заметки ")
	if !setup && !cardAction && t.Lesson == "" && t.analysis.Relation != "" && t.analysis.Confidence >= minConfidence && t.analysis.clearQuestion() {
		if t.analysis.Relation == "recall" || t.analysis.Relation == "detail" {
			remind, personal = false, false
		}
		if t.analysis.Tracking != nil && contains(lower, "верни ", "исправь ") &&
			!contains(lower, "аудитор", "отмен", "задач", "домаш", "замет", "преподавател", "перенос", "удали", "добавь") {
			personal = false
		}
	}
	if (daily || remind) && !contains(lower, "аудитор", "отмени ", "перенеси ", "запиши ", "задач", "задан", "удали ", "заметк") {
		personal = false
	}
	if daily && remind && contains(lower, "выключ", "отключ") {
		return say("Уточните отдельно настройки ежедневной отправки и напоминаний. Ничего не изменил."), nil
	}
	support := contains(lower, "сообщи об ошибке", "напиши в поддержку", "сообщить об ошибке", "отправь в поддержку", "создай обращение")
	if contains(lower, "только у меня", "только для меня") {
		support = false
	}
	if refusal.MatchString(lower) && (contains(lower, "меняй", "менять", "сменить", "перевод", "подписывай", "отправляй") || binding || subscribe || daily || remind || personal || support || intents["change_group"] || intents["register"]) {
		return say("Ничего не изменил."), nil
	}
	if (support || personal) && (binding || remind || daily || subscribe) || support && personal {
		return say("Уточните действие отдельно. Пока ничего не изменил."), nil
	}
	if len(t.analysis.Actions) > 0 && t.analysis.Confidence < minConfidence && (binding || daily || remind || personal || support) {
		return say("Уточните, что изменить. Пока ничего не сохранено."), nil
	}
	if (binding || subscribe || daily || remind || support || personal) && strings.Contains(lower, "?") {
		return say("Вы хотите внести изменение? Напишите просьбу утвердительно."), nil
	}
	if (daily || remind) && len(t.analysis.Actions) > 0 && (daily && !intents["daily_on"] && !intents["daily_off"] || remind && !intents["reminder"] || intents["unknown"]) {
		return say("Уточните действие и время уведомления. Настройки не изменены."), nil
	}
	if binding || subscribe || daily || remind || subgroupPattern.MatchString(lower) && contains(lower, "постав", "выбери", "смени") {
		if setup && !binding {
			return say("Сначала выберите своё расписание через /start."), nil
		}
		if binding && !intents["register"] && !intents["change_group"] && len(t.analysis.Actions) > 0 && !strings.HasPrefix(lower, "сделать основной") {
			return say("Уточните новую привязку. Например, «Я студент ИГХТУ, группа 4/147»."), nil
		}
		if u.ID != t.acct.University && !binding && !subscribe {
			return say("Выберите вуз основной привязки."), nil
		}
		p := &proposal{University: u.ID}
		var lines []string
		if binding || subscribe {
			if t.acct.Role == "teacher" && !contains(lower, "студент") {
				if subscribe || fields["group"] != "" {
					return say("В роли преподавателя группы доступны только для просмотра."), nil
				}
			}
			if query := fields["group"]; query != "" {
				group, choices, err := t.group(ctx, u.ID, query)
				if err != nil || group == nil {
					if !daily && !remind {
						t.offer(u.ID, choices, false, binding, subscribe)
					}
					return choices, err
				}
				p.Group = group.ID
				p.Primary = binding
				action := "Подписка на группу "
				if binding {
					action = "Основная группа студента "
				}
				lines = append(lines, action+group.Name+" · "+u.Name)
			} else if teacher := fields["teacher"]; teacher != "" && binding {
				name, choices, err := t.teacher(ctx, u.ID, teacher)
				if err != nil || name == "" {
					if !daily && !remind {
						t.offer(u.ID, choices, true, binding, false)
					}
					return choices, err
				}
				p.Teacher = name
				p.Publication, err = repository.NewPersonalScheduleRepository(t.DB).PublicationRevision(ctx, u.ID)
				if err != nil {
					return Result{}, err
				}
				lines = append(lines, "Преподаватель · "+name+" · "+u.Name)
			} else {
				return say("Укажите группу студента или ФИО преподавателя и вуз."), nil
			}
		}
		if daily {
			v := ""
			if !contains(lower, "отключ", "выключ") {
				if len(timePattern.FindAllStringSubmatch(lower, -1)) > 1 {
					return say("Укажите одно время отправки."), nil
				}
				if m := timePattern.FindStringSubmatch(lower); m != nil {
					v = clockText(m[1])
				} else {
					v = clockText(fields["time"])
					if v == "" {
						for _, w := range strings.Fields(lower) {
							if strings.Contains(lower, "в "+w+" утра") {
								v = clockText(w)
							}
						}
					}
				}
				if v == "" {
					return say("Укажите время ЧЧ:ММ, например 07:00. " + u.Timezone), nil
				}
				lines = append(lines, "Ежедневно в "+v+" · "+u.Timezone)
			} else {
				lines = append(lines, "Ежедневная отправка выключена")
			}
			p.Daily = &v
		}
		if remind {
			n := 0
			if !contains(lower, "выключ", "отключ") {
				n, _ = durationMinutes(fields["minutes"])
				if m := minutesPattern.FindStringSubmatch(lower); m != nil {
					n, _ = strconv.Atoi(m[1])
				}
				if n < 5 || n > 180 {
					return say("Укажите от 5 до 180 минут до занятия."), nil
				}
				lines = append(lines, fmt.Sprintf("Напоминать за %d мин до занятия", n))
			} else {
				lines = append(lines, "Напоминания выключены")
			}
			p.Reminder = &n
		}
		if m := subgroupPattern.FindStringSubmatch(lower); m != nil {
			n, _ := strconv.Atoi(m[1])
			if n > 10 || binding || t.acct.Role != "student" {
				return say("Выберите подгруппу основной группы отдельно."), nil
			}
			p.Subgroup = &n
			lines = append(lines, "Подгруппа "+m[1])
		}
		p.Summary = strings.Join(lines, "\n")
		return t.propose(p, binding || subscribe || p.Subgroup != nil), nil
	}
	if setup && fields["group"] == "" && fields["teacher"] == "" {
		return say("Напишите роль, вуз и группу или ФИО. Либо откройте /start."), nil
	}
	if t.selected == nil {
		if title := dictionaryMatch(aliases, t.Text, "subject", u.ID); title != "" {
			fields["dictionary_subject"] = title
			fields["subject"] = title
		}
	}
	return t.scheduleReply(ctx, u, fields, personal, support)
}

func (t *turn) group(ctx context.Context, university, query string) (*domain.Group, Result, error) {
	group, rows, err := catalog.LookupGroup(ctx, repository.NewGroupRepository(t.DB), university, query)
	if err != nil || group != nil {
		return group, Result{}, err
	}
	result := say("Группа не найдена. Проверьте название.")
	for _, g := range rows[:min(5, len(rows))] {
		result.Choices = append(result.Choices, g.Name)
	}
	if len(rows) > 0 {
		result = numbered("Уточните группу. Похожие варианты", result.Choices)
	}
	return nil, result, nil
}

func (t *turn) teacher(ctx context.Context, u, query string) (string, Result, error) {
	names, err := t.schedule.FindTeachers(ctx, u, query)
	if err != nil {
		return "", Result{}, err
	}
	for _, name := range names {
		if searchtext.TokenKey(name) == searchtext.TokenKey(query) {
			return name, Result{}, nil
		}
	}
	if len(names) == 1 {
		return names[0], Result{}, nil
	}
	if len(names) == 0 {
		return "", say("Преподаватель не найден. Уточните фамилию или вуз."), nil
	}
	return "", numbered("Уточните ФИО", names[:min(len(names), 5)]), nil
}

func requestDate(text string, now time.Time) (time.Time, bool) {
	if offset, ok := dateOffset(text, now); ok {
		return helpers.NormalizeDate(now.AddDate(0, 0, offset)), true
	}
	for _, word := range strings.Fields(text) {
		if offset, ok := dateOffset(strings.Trim(word, "?!,."), now); ok {
			return helpers.NormalizeDate(now.AddDate(0, 0, offset)), true
		}
	}
	return helpers.NormalizeDate(now), false
}
