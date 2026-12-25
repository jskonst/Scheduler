package admin

import (
	"fmt"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/domain"
	"github.com/J0es1ick/Scheduler/internal/repository"
	"github.com/jmoiron/sqlx"
)

func testSubjectChoices(t *testing.T, db *sqlx.DB, ask func(string, string, string) assistant.Result, now, from, to time.Time) {
	t.Helper()
	ctx := t.Context()
	repo := repository.NewLessonRepository(db)
	if _, err := repository.NewUniversityRepository(db).CreateUniversity(ctx, "other", "Другой вуз", "Другой", "", true); err != nil {
		t.Fatal(err)
	}
	if _, err := repository.NewGroupRepository(db).CreateGroup(ctx, "other1", "other", "3/208", true); err != nil {
		t.Fatal(err)
	}
	if _, err := repository.NewSemesterRepository(db).CreateSemester(ctx, "term2", "other", "Семестр", from, to); err != nil {
		t.Fatal(err)
	}
	for i, name := range []string{"Теория игр", "Теория чисел", "Теория поля"} {
		l := domain.Lesson{ID: fmt.Sprint("elective", i), UniversityID: "chem", SemesterID: "term", GroupID: "4/148", DayOfWeek: 2, TimeStart: fmt.Sprintf("%02d:00", 10+2*i), TimeEnd: fmt.Sprintf("%02d:30", 11+2*i), WeekType: domain.WeekTypeEvery, Subject: name, Teacher: "Петров Н. И.", Type: domain.LessonTypeLecture, Room: "102", ValidFrom: &from, ValidTo: &to, UpdatedAt: now}
		if i == 2 {
			l.UniversityID, l.SemesterID, l.GroupID = "other", "term2", "other1"
		}
		if err := repo.UpsertLesson(ctx, l); err != nil {
			t.Fatal(err)
		}
	}
	ask("telegram", "/new", "сброшен")
	db.MustExec("INSERT INTO ai_dictionary(alias,value,kind) VALUES('игрухи','Теория чисел','subject')")
	db.MustExec("INSERT INTO ai_subject_aliases(university_id,alias,value) VALUES('chem','игрухи','Теория игр'),('other','игрухи','Теория поля')")
	ask("telegram", "Сколько пар по игрухи у 4/148 завтра?", "Теория игр")
	ask("mini", "А в четверг?", "Теория игр")
	db.MustExec("DELETE FROM ai_subject_aliases WHERE university_id='chem' AND alias='игрухи'")
	ask("telegram", "/new", "сброшен")
	ask("telegram", "Сколько пар по игрухи у 4/148 завтра?", "Теория чисел")
	ask("telegram", "/new", "сброшен")
	if os.Getenv("SCHEDULER_AI_EXPECT_SHORTHAND") == "1" {
		ask("telegram", "Сколько занятий по матёше завтра у 4/147?", "Математика")
		ask("mini", "А в среду?", "Математика")
		ask("telegram", "/new", "сброшен")
	}
	options := ask("telegram", "Сколько пар по теории у 4/148 завтра?", "Уточните дисциплину")
	if len(options.Choices) != 2 || strings.Contains(options.Text, "поля") {
		t.Fatal(options)
	}
	picked := ask("telegram", "1", "Всего пар — 1")
	for _, part := range []string{"22.12.2026", "4/148", options.Choices[0]} {
		if !strings.Contains(picked.Text, part) {
			t.Fatal(picked)
		}
	}
	ask("mini", "А в четверг?", options.Choices[0])
	ask("telegram", "/new", "сброшен")
	options = ask("telegram", "Сколько пар по теории у 4/148 завтра?", "Уточните дисциплину")
	db.MustExec("UPDATE lessons SET subject='Теория вероятностей' WHERE group_id='4/148' AND subject=$1", options.Choices[0])
	ask("telegram", options.Choices[0], "больше нет")
	db.MustExec("UPDATE groups SET is_active=false WHERE id='4/148'")
	if names, err := repo.GetDisciplineNames(ctx, "chem"); err != nil || len(names) != 1 || names[0] != "Математика" {
		t.Fatal(names, err)
	}
	db.MustExec("UPDATE groups SET is_active=true WHERE id='4/148'")
	if os.Getenv("SCHEDULER_AI_EXPECT_GROUNDING") == "1" {
		db.MustExec("UPDATE lessons SET subject='Моделирование процессов теплообмена' WHERE id='elective0'")
		ask("telegram", "/new", "сброшен")
		ask("telegram", "Сколько занятий по моделированию процессов у 4/148 завтра?", "Всего пар — 1")
		ask("mini", "А в среду?", "Моделирование процессов теплообмена")
		ask("telegram", "В среду у 4/148 сколько занятий по моделированию процессов?", "Уточните дисциплину")
		ask("telegram", "отмена", "Отменено")
		ask("mini", "А завтра?", "Моделирование процессов теплообмена")
		ask("telegram", "Сколько занятий по моделированию процессов у 4/147 завтра?", "Уточните дисциплину")
		ask("telegram", "отмена", "Отменено")
		ask("mini", "А в четверг?", "4/148")
	}
	ask("telegram", "/new", "сброшен")
}
