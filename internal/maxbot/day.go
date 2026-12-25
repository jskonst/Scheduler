package maxbot

import (
	"context"
	"strings"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
	"github.com/J0es1ick/Scheduler/internal/service/catalog"
)

func (b *Bot) requestedDay(ctx context.Context, input string, now time.Time, memory assistant.DayMemory) (assistant.DayQuery, bool) {
	if b.Assistant != nil {
		if follow, ok := memory.FollowUp(input, now); ok {
			return follow.Resolve(now, memory)
		}
	}
	switch strings.ToLower(input) {
	case "/tomorrow", "завтра":
		return assistant.DayQuery{Offset: 1}, true
	case "/today", "/start", "сегодня":
		return assistant.DayQuery{}, true
	}
	if len(strings.Fields(input)) == 1 && searchtext.LooksLikeGroup(input) && !strings.HasPrefix(input, "/") {
		return assistant.DayQuery{Group: input}, true
	}
	if request, ok := memory.Parse(ctx, b.Assistant, input, now); ok {
		return request.Resolve(now, memory)
	}
	return assistant.DayQuery{}, b.Assistant == nil
}

func groupView(ctx context.Context, groups catalog.GroupLookup, view profile, query string) (profile, string, error) {
	if query == "" {
		return view, "", nil
	}
	group, similar, err := catalog.LookupGroup(ctx, groups, view.University, query)
	if err != nil {
		return view, "", err
	}
	if group == nil {
		if len(similar) == 0 {
			return view, "Не нашёл группу в выбранном вузе. Уточните номер.", nil
		}
		names := make([]string, 0, len(similar))
		for _, candidate := range similar {
			names = append(names, candidate.Name)
		}
		return view, "Уточните группу. Похожие варианты — " + strings.Join(names, ", "), nil
	}
	view.Role = "student"
	view.Target = option{group.ID, group.Name}
	return view, "", nil
}
