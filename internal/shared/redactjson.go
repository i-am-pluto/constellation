package shared

import (
	"bytes"
	"encoding/json"
)

// namesKey is the top-level key of an answer whose map is keyed by repo names: a repo called
// `token-service` does not make its directory a secret.
const namesKey = "repos"

// commandsKey lists commands, which are redacted by RedactCommand.
const commandsKey = "read_only_commands"

type jsonRedactor struct {
	in  *json.Decoder
	out bytes.Buffer
	enc *json.Encoder
}

// RedactJSON is the encoded value with the rules of RedactValue applied, keys in the order they were.
func RedactJSON(data []byte) ([]byte, error) {
	r := &jsonRedactor{in: json.NewDecoder(bytes.NewReader(data))}
	r.in.UseNumber()
	r.enc = json.NewEncoder(&r.out)
	r.enc.SetEscapeHTML(false)
	r.out.Grow(len(data))
	token, err := r.in.Token()
	if err == nil {
		err = r.value(token, false, 0)
	}
	return r.out.Bytes(), err
}

func (r *jsonRedactor) write(value any) error {
	if err := r.enc.Encode(value); err != nil {
		return err
	}
	// Encode ends every value with a newline.
	r.out.Truncate(r.out.Len() - 1)
	return nil
}

// value writes the value that starts with token.
func (r *jsonRedactor) value(token json.Token, secret bool, depth int) error {
	switch v := token.(type) {
	case json.Delim:
		return r.container(v, secret, depth)
	case string:
		return r.write(redactString(secret, v))
	case json.Number:
		if secret {
			return r.write(Redacted)
		}
	}
	return r.write(token)
}

func (r *jsonRedactor) container(open json.Delim, secret bool, depth int) error {
	r.out.WriteByte(byte(open))
	for first := true; r.in.More(); first = false {
		if !first {
			r.out.WriteByte(',')
		}
		token, err := r.in.Token()
		if err != nil {
			return err
		}
		under := secret
		if open == '{' {
			key, _ := token.(string)
			under = SecretUnder(secret, key)
			if err := r.write(Redact(key)); err != nil {
				return err
			}
			r.out.WriteByte(':')
			if token, err = r.in.Token(); err != nil {
				return err
			}
			if depth == 0 && key == namesKey {
				// Its keys are names; what is in it is still checked as text.
				if err := r.names(token); err != nil {
					return err
				}
				continue
			}
			// Which flag of a command carries a secret depends on its program, not on the text alone.
			if key == commandsKey && !under && token == json.Delim('[') {
				if err := r.commands(); err != nil {
					return err
				}
				continue
			}
		}
		if err := r.value(token, under, depth+1); err != nil {
			return err
		}
	}
	closing, err := r.in.Token()
	if err != nil {
		return err
	}
	r.out.WriteByte(byte(closing.(json.Delim)))
	return nil
}

// commands writes the rest of a list of commands, whose `[` was read.
func (r *jsonRedactor) commands() error {
	r.out.WriteByte('[')
	for first := true; r.in.More(); first = false {
		if !first {
			r.out.WriteByte(',')
		}
		token, err := r.in.Token()
		if err != nil {
			return err
		}
		if command, ok := token.(string); ok {
			err = r.write(RedactCommand(command))
		} else {
			err = r.value(token, false, 2)
		}
		if err != nil {
			return err
		}
	}
	if _, err := r.in.Token(); err != nil {
		return err
	}
	r.out.WriteByte(']')
	return nil
}

// names writes a flat map of name to text, or any other value as usual.
func (r *jsonRedactor) names(token json.Token) error {
	if token != json.Delim('{') {
		return r.value(token, false, 1)
	}
	r.out.WriteByte('{')
	for first := true; r.in.More(); first = false {
		if !first {
			r.out.WriteByte(',')
		}
		for i := range 2 {
			part, err := r.in.Token()
			if err != nil {
				return err
			}
			if err := r.value(part, false, 2); err != nil {
				return err
			}
			if i == 0 {
				r.out.WriteByte(':')
			}
		}
	}
	if _, err := r.in.Token(); err != nil {
		return err
	}
	r.out.WriteByte('}')
	return nil
}
