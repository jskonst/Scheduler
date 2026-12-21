package admin

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestMessengerControlsRequireOwner(t *testing.T) {
	for _, route := range []string{"GET /api/messengers", "PUT /api/messengers/{channel}", "POST /api/messengers/max/webhook"} {
		required := roleForPattern(route)
		if required != "owner" || roleAllows("operator", required) || !roleAllows("owner", required) {
			t.Fatalf("unexpected access for %s: %s", route, required)
		}
	}
}

func TestMessengerRequestValidation(t *testing.T) {
	s := &Server{}
	for _, test := range []struct {
		payload string
		status  int
	}{
		{`{"channel":"telegram","version":1,"enabled":true,"all_universities":true}`, 400},
		{`{"channel":"max","version":1,"enabled":true,"all_universities":false}`, 400},
		{`{"channel":"max","version":1,"enabled":false,"all_universities":false,"university_ids":["a","a"]}`, 400},
		{`{"channel":"max","version":1,"enabled":true,"all_universities":true}`, 409},
	} {
		req := httptest.NewRequest(http.MethodPut, "/api/messengers/max", strings.NewReader(test.payload))
		req.SetPathValue("channel", "max")
		rec := httptest.NewRecorder()
		s.handleSaveMessenger(rec, req)
		if rec.Code != test.status {
			t.Fatalf("got %d for %s", rec.Code, test.payload)
		}
	}
}
