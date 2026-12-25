package assistant

import "time"

func (t Tracking) inherits(field string) bool {
	switch field {
	case "group":
		return t.Group == "keep"
	case "date":
		return t.Date == "keep"
	case "subject":
		return t.Subject == "keep"
	}
	return false
}

func (p Analysis) validAudit() bool {
	o := p.Audit
	return p.Origin == nil && p.Tracking != nil && p.Tracking.inherits(o.Field) && p.Confidence >= .88 &&
		p.QuestionConfidence >= .88 && p.Reference == 0 && p.TopicReference == 0 && p.Review == "" &&
		(p.Relation == "follow" || p.Relation == "carry") && p.Actions[0].Intent == "schedule" &&
		o.Source == "hint" && o.Step > 0 && o.Step <= historyLimit
}

func (r DayRequest) resolveAudit(now time.Time, memory DayMemory) (DayQuery, bool) {
	o := *r.audit
	if !r.tracking.inherits(o.Field) || o.Source != "hint" {
		return DayQuery{Pending: "review"}, false
	}
	fix, ok := (DayRequest{origin: &o}).resolveOrigin(memory, now)
	if !ok {
		return fix, false
	}
	query, ok := r.resolveTracking(now, memory.Repaired(fix, now))
	if ok {
		query.patch = o
	}
	return query, ok
}
