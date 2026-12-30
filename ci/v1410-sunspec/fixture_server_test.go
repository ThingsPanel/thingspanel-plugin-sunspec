package main

import (
	"bytes"
	"testing"
)

func TestResponse(t *testing.T) {
	f := fixture{40000, 1, []uint16{0x5375, 0x6e53}}
	p := []byte{3, 0x9c, 0x40, 0, 2}
	x, ok, bad := response(f, 1, p)
	if !ok || bad || !bytes.Equal(x, []byte{3, 4, 'S', 'u', 'n', 'S'}) {
		t.Fatal(x)
	}
	for _, fc := range []byte{4, 6, 16} {
		p[0] = fc
		x, ok, bad = response(f, 1, p)
		if ok || !bad || x[0] != (fc|128) {
			t.Fatal(x)
		}
	}
	p[0] = 3
	if _, ok, bad = response(f, 2, p); ok || bad {
		t.Fatal("wrong unit")
	}
}
