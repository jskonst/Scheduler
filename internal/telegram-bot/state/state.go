package state

import (
	"context"
	"slices"
	"sync"
	"time"

	"github.com/J0es1ick/Scheduler/internal/telegram-bot/dto"
)

type Manager struct {
	mu         sync.Mutex
	userStates map[int64]entry
	ttl        time.Duration
	now        func() time.Time
}

func (m *Manager) PruneExpired() int {
	m.mu.Lock()
	defer m.mu.Unlock()
	now := m.now()
	removed := 0
	for userID, item := range m.userStates {
		if !item.expiresAt.After(now) {
			delete(m.userStates, userID)
			removed++
		}
	}
	return removed
}

func (m *Manager) StartCleanup(ctx context.Context, interval time.Duration) <-chan struct{} {
	if interval <= 0 {
		interval = time.Minute
	}
	done := make(chan struct{})
	go func() {
		defer close(done)
		ticker := time.NewTicker(interval)
		defer ticker.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				m.PruneExpired()
			}
		}
	}()
	return done
}

type entry struct {
	state     dto.UserState
	expiresAt time.Time
}

const defaultTTL = 30 * time.Minute

func NewManager() *Manager {
	return NewManagerWithTTL(defaultTTL)
}

func NewManagerWithTTL(ttl time.Duration) *Manager {
	if ttl <= 0 {
		ttl = defaultTTL
	}
	return &Manager{
		userStates: make(map[int64]entry),
		ttl:        ttl,
		now:        time.Now,
	}
}

func (m *Manager) Get(userID int64) *dto.UserState {
	m.mu.Lock()
	defer m.mu.Unlock()
	item, ok := m.userStates[userID]
	if !ok {
		return nil
	}
	if !item.expiresAt.After(m.now()) {
		delete(m.userStates, userID)
		return nil
	}
	stateCopy := item.state
	stateCopy.LastDay.Trail = slices.Clone(item.state.LastDay.Trail)
	return &stateCopy
}

func (m *Manager) Set(userID int64, state *dto.UserState) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if state == nil {
		delete(m.userStates, userID)
		return
	}
	stateCopy := *state
	stateCopy.LastDay.Trail = slices.Clone(state.LastDay.Trail)
	m.userStates[userID] = entry{
		state:     stateCopy,
		expiresAt: m.now().Add(m.ttl),
	}
}

func (m *Manager) Delete(userID int64) {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.userStates, userID)
}
