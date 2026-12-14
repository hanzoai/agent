package agent

import (
	"context"
	"database/sql"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"
)

// TestStoreRecoversAfterHostEvictsOrgDB reproduces the production outage where
// a host-owned OrgStore evicts an idle *sql.DB (closing it) and later reopens
// a fresh *sql.DB for the same org. Previously store.byOrg cached the adapted
// orm.DB forever without calling Deps.Open again, so (1) the host's idle clock
// never refreshed and (2) every subsequent call failed with
// `sql: database is closed` until process restart.
func TestStoreRecoversAfterHostEvictsOrgDB(t *testing.T) {
	dir := t.TempDir()
	dbPath := filepath.Join(dir, "hanzo.db")
	sharesPath := filepath.Join(dir, "shares.db")

	openRaw := func(path string) *sql.DB {
		t.Helper()
		db, err := sql.Open("sqlite", path)
		if err != nil {
			t.Fatalf("open sqlite %s: %v", path, err)
		}
		t.Cleanup(func() { _ = db.Close() })
		return db
	}

	var mu sync.Mutex
	curOrg := openRaw(dbPath)
	curShares := openRaw(sharesPath)
	var orgCalls atomic.Int32
	var shareCalls atomic.Int32

	st := newStore(
		dir,
		func(org string) (*sql.DB, error) {
			orgCalls.Add(1)
			mu.Lock()
			defer mu.Unlock()
			return curOrg, nil
		},
		func() (*sql.DB, error) {
			shareCalls.Add(1)
			mu.Lock()
			defer mu.Unlock()
			return curShares, nil
		},
	)
	t.Cleanup(func() { _ = st.closeAll() })

	ctx := context.Background()
	conv, err := st.loadOrCreateConversation(ctx, "hanzo", "user-1", "", "hello")
	if err != nil {
		t.Fatalf("initial create: %v", err)
	}
	if _, err := st.appendMessage(ctx, "hanzo", conv.Id(), "user", "gu'", "", nil); err != nil {
		t.Fatalf("initial append: %v", err)
	}
	if _, err := st.index(); err != nil {
		t.Fatalf("initial shares index: %v", err)
	}
	callsBefore := orgCalls.Load()
	if callsBefore < 2 {
		t.Fatalf("expected Deps.Open called on every access to keep host idle clock warm, got %d", callsBefore)
	}

	// Simulate host OrgStore.reclaim() evicting and closing the first *sql.DB,
	// then serving a freshly opened handle on the next request.
	mu.Lock()
	oldOrg := curOrg
	curOrg = openRaw(dbPath)
	oldShares := curShares
	curShares = openRaw(sharesPath)
	mu.Unlock()
	if err := oldOrg.Close(); err != nil {
		t.Fatalf("close evicted org db: %v", err)
	}
	if err := oldShares.Close(); err != nil {
		t.Fatalf("close evicted shares db: %v", err)
	}

	items, err := st.listConversations(ctx, "hanzo", false, func(cv *Conversation) bool { return cv.User == "user-1" })
	if err != nil {
		t.Fatalf("listConversations after host eviction failed (regression): %v", err)
	}
	if len(items) != 1 || items[0].Id() != conv.Id() {
		t.Fatalf("expected 1 persisted conversation %q, got %d", conv.Id(), len(items))
	}
	if _, err := st.appendMessage(ctx, "hanzo", conv.Id(), "assistant", "hi", "enso", nil); err != nil {
		t.Fatalf("appendMessage after host eviction failed: %v", err)
	}
	if _, err := st.index(); err != nil {
		t.Fatalf("index after shares eviction failed: %v", err)
	}
	if shareCalls.Load() < 2 {
		t.Fatalf("expected Deps.Shares called on every index access, got %d", shareCalls.Load())
	}
}
