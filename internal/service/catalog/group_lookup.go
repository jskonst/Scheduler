package catalog

import (
	"context"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/searchtext"
)

type GroupLookup interface {
	GetGroupByName(context.Context, string, string) (*domain.Group, error)
	FindActiveByName(context.Context, string, string) ([]domain.Group, error)
}

func LookupGroup(ctx context.Context, store GroupLookup, universityID, query string) (*domain.Group, []domain.Group, error) {
	variants := searchtext.GroupQueryVariants(query)
	if universityID == "" || variants[0] == "" {
		return nil, nil, nil
	}
	var matches []domain.Group
	for index, variant := range variants {
		group, err := store.GetGroupByName(ctx, universityID, variant)
		if err != nil {
			return nil, nil, err
		}
		if group != nil && group.IsActive && !group.Suggested && group.UniversityID == universityID {
			if index == 0 {
				return group, nil, nil
			}
			if len(matches) == 0 || matches[0].ID != group.ID {
				matches = append(matches, *group)
			}
		}
	}
	if len(matches) == 1 {
		return &matches[0], nil, nil
	}
	if len(matches) > 1 {
		return nil, matches, nil
	}
	var suggestions []domain.Group
	for _, variant := range variants {
		rows, err := store.FindActiveByName(ctx, universityID, variant)
		if err != nil {
			return nil, nil, err
		}
		for _, group := range rows {
			if group.IsActive && group.UniversityID == universityID {
				suggestions = append(suggestions, group)
			}
		}
		if len(suggestions) > 0 {
			break
		}
	}
	return nil, suggestions, nil
}
