package assistant

import (
	"strings"

	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

type dictionaryEntry struct {
	Alias, Value, Kind, University string
}

func dictionaryMatch(entries []dictionaryEntry, text, kind, university string) string {
	key := " " + searchtext.TokenKey(text) + " "
	var value string
	longest, local := 0, false
	for _, entry := range entries {
		if entry.Kind != kind || entry.University != "" && entry.University != university {
			continue
		}
		alias := searchtext.TokenKey(entry.Alias)
		scoped := entry.University != ""
		if alias == "" || len(alias) < longest || len(alias) == longest && (local || !scoped) || !strings.Contains(key, " "+alias+" ") {
			continue
		}
		longest, local, value = len(alias), scoped, entry.Value
	}
	return value
}
