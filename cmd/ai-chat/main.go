package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/J0es1ick/Scheduler/internal/assistant"
)

type console struct {
	send    *json.Encoder
	receive *json.Decoder
	version string
	last    *assistant.Analysis
	failure error
}

func (c *console) Parse(_ context.Context, req assistant.Request) (assistant.Analysis, error) {
	var res struct {
		assistant.Analysis
		Error string
	}
	err := c.send.Encode(req)
	if err == nil {
		err = c.receive.Decode(&res)
	}
	if err != nil {
		c.failure = err
		return assistant.Analysis{}, err
	}
	if res.Error != "" {
		return assistant.Analysis{}, assistant.ErrInvalid
	}
	if res.Version != c.version {
		return assistant.Analysis{}, assistant.ErrProtocol
	}
	c.last = &res.Analysis
	return res.Analysis, nil
}

func (c *console) Rank(_ context.Context, req assistant.CatalogRequest) (assistant.CatalogScores, error) {
	var result assistant.CatalogScores
	err := c.send.Encode(req)
	if err == nil {
		err = c.receive.Decode(&result)
	}
	if err != nil {
		c.failure = err
		return result, err
	}
	if result.Version != c.version {
		return result, assistant.ErrProtocol
	}
	return result, nil
}

func (c *console) diagnostics() string {
	if c.last == nil {
		return "Локальная обработка без вызова модели"
	}
	a := c.last
	intent := "—"
	if len(a.Actions) > 0 {
		intent = a.Actions[0].Intent
	}
	parts := []string{intent}
	for _, label := range []string{a.Question, a.Relation, a.Conflict, a.Transition} {
		if label != "" && label != parts[len(parts)-1] {
			parts = append(parts, label)
		}
	}
	if t := a.Tracking; t != nil {
		parts = append(parts, "группа="+t.Group, "дата="+t.Date, "предмет="+t.Subject)
	}
	if a.Reference > 0 {
		parts = append(parts, fmt.Sprintf("контекст %d ходов назад", a.Reference))
	}
	if a.Review != "" {
		parts = append(parts, "проверка="+a.Review)
	}
	if a.Origin != nil {
		parts = append(parts, fmt.Sprintf("исправление=%s · шаг от конца=%d · источник=%s", a.Origin.Field, a.Origin.Step, a.Origin.Source))
	}
	if a.Audit != nil {
		parts = append(parts, fmt.Sprintf("автопроверка=%s · шаг от конца=%d", a.Audit.Field, a.Audit.Step))
	}
	if a.Reliability != nil {
		parts = append(parts, fmt.Sprintf("уверенность в исходном разборе %.1f%%", *a.Reliability*100))
	} else {
		parts = append(parts, "нет отдельной оценки уверенности")
	}
	return strings.Join(parts, " · ")
}

const help = "/reset — начать заново · /debug — показать или скрыть разбор · /exit — выйти"

func chat(c *console, input io.Reader, out io.Writer, debug bool) error {
	return chatAt(c, input, out, debug, time.Now().In(time.FixedZone("MSK", 3*3600)))
}
func chatAt(c *console, input io.Reader, out io.Writer, debug bool, base time.Time) error {
	fmt.Fprintf(out, "Scheduler AI · %s\nУчебный пример · %s · ваша группа 4/147\nДанные вымышлены. Подключения к ботам и базе нет.\n%s\n", c.version[:10], base.Format("02.01.2006, 15:04"), help)
	reader := bufio.NewScanner(input)
	start := time.Now()
	var memory assistant.DayMemory
	for {
		fmt.Fprint(out, "\nВы › ")
		if !reader.Scan() {
			return reader.Err()
		}
		line := strings.TrimSpace(strings.TrimPrefix(reader.Text(), "\uFEFF"))
		switch line {
		case "":
			continue
		case "/exit", "/quit":
			return nil
		case "/reset", "/start":
			memory = assistant.DayMemory{}
			fmt.Fprintln(out, "Контекст сброшен.")
			continue
		case "/debug":
			debug = !debug
			if debug {
				fmt.Fprintln(out, "Разбор включён.")
			} else {
				fmt.Fprintln(out, "Разбор скрыт.")
			}
			continue
		case "/help":
			fmt.Fprintln(out, help)
			continue
		}
		if !utf8.ValidString(line) || utf8.RuneCountInString(line) > 1024 {
			fmt.Fprintln(out, "Введите текст до 1024 символов.")
			continue
		}
		now := base.Add(time.Since(start))
		c.last = nil
		var text string
		memory, text = respond(c, memory, line, now)
		if c.failure != nil {
			return c.failure
		}
		fmt.Fprintln(out, "Scheduler › "+text)
		if debug {
			fmt.Fprintln(out, "["+c.diagnostics()+"]")
		}
	}
}

func run() error {
	defaultModel := ".runtime/scheduler-ai/candidate-15/model.npz"
	for _, version := range []int{33, 32, 31, 30, 29, 28, 27, 26, 25, 24, 23, 22, 21, 20, 19} {
		candidate := fmt.Sprintf(".runtime/scheduler-ai/candidate-%d/model.npz", version)
		if _, err := os.Stat(candidate); err == nil {
			defaultModel = candidate
			break
		}
	}
	path := flag.String("model", defaultModel, "файл модели")
	python := flag.String("python", "python", "путь к Python с NumPy")
	debug := flag.Bool("debug", false, "показывать разбор")
	flag.Parse()
	cmd := exec.Command(*python, "-m", "ai.console", "--model", *path)
	cmd.Stderr = os.Stderr
	in, err := cmd.StdinPipe()
	if err != nil {
		return err
	}
	out, err := cmd.StdoutPipe()
	if err != nil {
		return err
	}
	if err = cmd.Start(); err != nil {
		return err
	}
	c := &console{send: json.NewEncoder(in), receive: json.NewDecoder(out)}
	var hello struct{ Version string }
	if err = c.receive.Decode(&hello); err == nil {
		if len(hello.Version) != 64 {
			err = errors.New("не удалось определить версию модели")
		} else {
			c.version = hello.Version
			err = chat(c, os.Stdin, os.Stdout, *debug)
		}
	}
	_ = in.Close()
	return errors.Join(err, cmd.Wait())
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, "Не удалось запустить локальный чат.", err)
		os.Exit(1)
	}
}
