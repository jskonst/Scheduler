package handlers

import (
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
	"github.com/J0es1ick/Scheduler/internal/telegram-bot/dto"
	tele "gopkg.in/telebot.v3"
)

type quickInputKind string

const (
	quickInputNone    quickInputKind = ""
	quickInputDate    quickInputKind = "date"
	quickInputOffset  quickInputKind = "offset"
	quickInputWeekday quickInputKind = "weekday"
	quickInputPeriod  quickInputKind = "period"
	quickInputGroup   quickInputKind = "group"
	quickInputTeacher quickInputKind = "teacher"
)

type quickInput struct {
	kind  quickInputKind
	value string
}

var (
	quickDatePattern    = regexp.MustCompile(`^\d{2}\.\d{2}\.(?:\d{2}|\d{4})$`)
	quickOffsetPattern  = regexp.MustCompile(`^-?[0-7]$`)
	quickIntegerPattern = regexp.MustCompile(`^-?\d+$`)
	quickWeekdays       = map[string]int{
		"понедельник": 1, "пн": 1,
		"вторник": 2, "вт": 2,
		"среда": 3, "ср": 3,
		"четверг": 4, "чт": 4,
		"пятница": 5, "пт": 5,
		"суббота": 6, "сб": 6,
		"воскресенье": 7, "вс": 7,
	}
)

func parseQuickInput(value string) quickInput {
	value = strings.TrimSpace(value)
	lower := strings.ToLower(value)
	switch lower {
	case "сегодня":
		return quickInput{kind: quickInputOffset, value: "0"}
	case "завтра":
		return quickInput{kind: quickInputOffset, value: "1"}
	case "неделя":
		return quickInput{kind: quickInputPeriod, value: "7"}
	case "две недели":
		return quickInput{kind: quickInputPeriod, value: "14"}
	}
	if quickOffsetPattern.MatchString(lower) {
		offset, _ := strconv.Atoi(lower)
		return quickInput{kind: quickInputOffset, value: strconv.Itoa(offset)}
	}
	if quickIntegerPattern.MatchString(lower) {
		return quickInput{}
	}
	if quickDatePattern.MatchString(lower) {
		return quickInput{kind: quickInputDate, value: lower}
	}
	if weekday := quickWeekdays[lower]; weekday > 0 {
		return quickInput{kind: quickInputWeekday, value: strconv.Itoa(weekday)}
	}
	if strings.HasPrefix(lower, "поиск ") {
		query := strings.TrimSpace(value[len("поиск "):])
		if query != "" {
			return quickInput{kind: quickInputTeacher, value: query}
		}
	}
	if looksLikeTeacherQuery(value) {
		return quickInput{kind: quickInputTeacher, value: value}
	}
	if searchtext.LooksLikeGroup(value) {
		return quickInput{kind: quickInputGroup, value: value}
	}
	return quickInput{}
}

func looksLikeTeacherQuery(value string) bool {
	if strings.EqualFold(strings.TrimSpace(value), "поиск") {
		return false
	}
	fields := strings.Fields(value)
	if len(fields) < 1 || len(fields) > 3 {
		return false
	}
	if len(fields) > 1 {
		first, _ := utf8.DecodeRuneInString(fields[0])
		if !unicode.IsUpper(first) {
			return false
		}
	}
	letters := 0
	cyrillic := 0
	for _, character := range value {
		if unicode.IsLetter(character) {
			letters++
			if unicode.In(character, unicode.Cyrillic) {
				cyrillic++
			}
			continue
		}
		if !unicode.IsSpace(character) && character != '.' && character != '-' && character != '–' && character != '—' {
			return false
		}
	}
	return letters >= 3 && cyrillic > 0
}

func (h *Handler) handleQuickTextInput(c tele.Context, input string, previous *dto.UserState) (bool, error) {
	request := parseQuickInput(input)
	ctx, cancel := reqCtx()
	defer cancel()
	var parsed assistant.DayRequest
	var followUp bool
	var memory assistant.DayMemory
	if previous != nil && h.Assistant != nil && h.AI == nil {
		memory = previous.LastDay
		parsed, followUp = memory.FollowUp(input, time.Now())
	}
	recognized := followUp
	if h.AI == nil && !followUp && (request.kind == quickInputNone || request.kind == quickInputGroup || request.kind == quickInputTeacher && request.value == input) {
		parsed, recognized = memory.Parse(ctx, h.Assistant, input, time.Now())
	}
	if !recognized && request.kind == quickInputNone {
		return false, nil
	}
	state, err := h.readyState(ctx, c.Sender().ID)
	if err != nil {
		return true, c.Send("Не удалось загрузить профиль. Попробуйте позже.")
	}
	if state == nil {
		return true, c.Send("Сначала настройте расписание: /start")
	}
	if previous != nil && (previous.UniversityID != state.UniversityID || previous.Role != state.Role ||
		previous.GroupID != state.GroupID || previous.TeacherID != state.TeacherID) {
		if followUp {
			return true, c.Send(assistant.ClarifyDay)
		}
		memory = assistant.DayMemory{}
	}
	state.LastDay = memory
	var day assistant.DayQuery
	if recognized {
		now := time.Now().In(h.universityLocation(ctx, state.UniversityID))
		var ok bool
		day, ok = parsed.Resolve(now, memory)
		if !ok {
			pending, prompt := memory.Clarify(day, now)
			state.LastDay = pending
			h.StateManager.Set(c.Sender().ID, state)
			return true, c.Send(prompt)
		}
		memory = memory.Repaired(day, now)
		state.LastDay = memory
		if day.Group != "" {
			request = quickInput{kind: quickInputGroup, value: day.Group}
		} else {
			request = quickInput{kind: quickInputOffset, value: strconv.Itoa(day.Offset)}
		}
	}
	if request.kind == quickInputGroup {
		return true, h.showGroupSearch(ctx, c, state, request.value, &day)
	}
	if request.kind == quickInputTeacher && state.Role == domain.RoleTeacher {
		return true, h.beginTeacherSearch(ctx, c, state, request.value, "quick")
	}
	if !state.GroupActive {
		return true, c.Send("Расписание временно недоступно. Привязка сохранена; её можно заменить в настройках.")
	}
	target := h.scheduleTarget(ctx, c)
	if target == nil {
		return true, nil
	}
	location := h.universityLocation(ctx, target.UniversityID)
	now := dateAtLocation(time.Now().In(location), location)
	switch request.kind {
	case quickInputDate:
		date, parseErr := parseScheduleDate(request.value, location)
		if parseErr != nil {
			return true, c.Send("Не удалось распознать дату. Пример: 08.01.2002")
		}
		return true, h.sendTargetDateWithHistory(ctx, c, target, date, memory)
	case quickInputOffset:
		offset, _ := strconv.Atoi(request.value)
		date := now.AddDate(0, 0, offset)
		if day.Question.Specific() {
			return true, h.sendQuestion(ctx, c, target, date, day.Question, memory)
		}
		return true, h.sendTargetDateWithHistory(ctx, c, target, date, memory)
	case quickInputWeekday:
		weekday, _ := strconv.Atoi(request.value)
		selected := now
		for weekdayNumber(selected) != weekday {
			selected = selected.AddDate(0, 0, 1)
		}
		return true, h.sendTargetDateWithHistory(ctx, c, target, selected, memory)
	case quickInputPeriod:
		daysCount, _ := strconv.Atoi(request.value)
		return true, h.sendTargetWeek(ctx, c, target, now, daysCount)
	case quickInputTeacher:
		return true, h.beginTeacherSearch(ctx, c, state, request.value, "quick")
	default:
		return false, nil
	}
}
