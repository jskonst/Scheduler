package assistant

import "strings"

func Parts(text string) []string {
	var result []string
	chars := []rune(text)
	for len(chars) > 0 {
		n := min(3800, len(chars))
		if n < len(chars) {
			for i := n; i > n/2; i-- {
				if chars[i] == '\n' {
					n = i
					break
				}
			}
		}
		result = append(result, strings.TrimSpace(string(chars[:n])))
		chars = chars[n:]
	}
	return result
}
