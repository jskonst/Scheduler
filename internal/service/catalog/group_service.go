package catalog

import (
	"context"

	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/messenger"
	"github.com/J0es1ick/Scheduler/internal/repository"
)

type GroupService struct {
	Scope     messenger.Scope
	groupRepo *repository.GroupRepository
}

func NewGroupService(groupRepo *repository.GroupRepository) *GroupService {
	return &GroupService{groupRepo: groupRepo}
}

func (s *GroupService) GetGroupsByUniversity(ctx context.Context, universityID string) ([]domain.Group, error) {
	if ok, err := s.Scope.Allows(ctx, universityID); err != nil || !ok {
		return nil, err
	}
	return s.groupRepo.GetGroupsByUniversityID(ctx, universityID)
}

func (s *GroupService) GetGroupByID(ctx context.Context, groupID string) (*domain.Group, error) {
	group, err := s.groupRepo.GetGroupByID(ctx, groupID)
	if err != nil || group == nil {
		return nil, err
	}
	if ok, err := s.Scope.Allows(ctx, group.UniversityID); err != nil || !ok {
		return nil, err
	}
	return group, nil
}

func (s *GroupService) GetGroupByName(ctx context.Context, universityID, groupName string) (*domain.Group, error) {
	group, err := s.groupRepo.GetGroupByName(ctx, universityID, groupName)
	if err != nil || group == nil {
		return nil, err
	}
	if ok, err := s.Scope.Allows(ctx, group.UniversityID); err != nil || !ok {
		return nil, err
	}
	return group, nil
}

func (s *GroupService) GetActiveGroupByToken(ctx context.Context, token string) (*domain.Group, error) {
	group, err := s.groupRepo.GetActiveGroupByToken(ctx, token)
	if err != nil || group == nil {
		return nil, err
	}
	if ok, err := s.Scope.Allows(ctx, group.UniversityID); err != nil || !ok {
		return nil, err
	}
	return group, nil
}

func (s *GroupService) FindActiveByName(
	ctx context.Context,
	universityID string,
	groupName string,
) ([]domain.Group, error) {
	groups, err := s.groupRepo.FindActiveByName(ctx, universityID, groupName)
	if err != nil || s.Scope.Channel == "" {
		return groups, err
	}
	scope, err := s.Scope.Read(ctx)
	if err != nil {
		return nil, err
	}
	filtered := groups[:0]
	for _, g := range groups {
		if scope.Includes(g.UniversityID) {
			filtered = append(filtered, g)
		}
	}
	return filtered, nil
}
