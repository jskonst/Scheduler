package main

import (
	"encoding/json"
	"errors"
	"flag"
	"io"
	"os"

	"github.com/J0es1ick/Scheduler/internal/assistant/discipline"
)

type example struct {
	University    string
	Shorthand     bool
	Text, Subject string
	Names         []string
	Scheduled     []string
}

func main() {
	lexicon := flag.Bool("lexicon", false, "export the subject vocabulary")
	flag.Parse()
	if *lexicon {
		if err := json.NewEncoder(os.Stdout).Encode(discipline.Vocabulary); err != nil {
			panic(err)
		}
		return
	}
	in, out := json.NewDecoder(os.Stdin), json.NewEncoder(os.Stdout)
	for {
		var batch []example
		if err := in.Decode(&batch); errors.Is(err, io.EOF) {
			return
		} else if err != nil {
			panic(err)
		}
		if len(batch) > 0 && batch[0].Shorthand {
			rows := make([][]discipline.Reading, len(batch))
			for i, row := range batch {
				rows[i] = discipline.Readings(row.University, row.Text, row.Subject, row.Names, row.Scheduled)
			}
			if err := out.Encode(rows); err != nil {
				panic(err)
			}
			continue
		}
		if len(batch) > 0 && batch[0].Scheduled != nil {
			rows := make([]struct {
				Items    []discipline.Candidate
				Evidence []discipline.Evidence
			}, len(batch))
			for i, row := range batch {
				rows[i].Items = discipline.Candidates(row.Text, row.Subject, row.Names)
				rows[i].Evidence = discipline.Ground(row.Text, row.Subject, rows[i].Items, row.Scheduled)
			}
			if err := out.Encode(rows); err != nil {
				panic(err)
			}
			continue
		}
		rows := make([][]discipline.Candidate, len(batch))
		for i, row := range batch {
			rows[i] = discipline.Candidates(row.Text, row.Subject, row.Names)
		}
		if err := out.Encode(rows); err != nil {
			panic(err)
		}
	}
}
