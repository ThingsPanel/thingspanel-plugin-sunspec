package main

import (
	"context"
	"math"
	"strings"
	"testing"
)

func model701Block(t *testing.T) []uint16 {
	t.Helper()
	def, ok := definitions[701]
	if !ok || def.length() != 153 {
		t.Fatal("unexpected official model 701 definition")
	}
	b := make([]uint16, def.length())
	at := 0
	for _, p := range def.Group.Points[2:] {
		switch p.Type {
		case "int16", "sunssf":
			b[at] = 0x8000
		case "uint16", "enum16", "uint32", "uint64", "bitfield32":
			for i := 0; i < p.Size; i++ {
				b[at+i] = 0xffff
			}
		}
		at += p.Size
	}
	put := func(name string, val uint64) {
		at := 0
		for _, p := range def.Group.Points[2:] {
			if p.Name == name {
				for i := 0; i < p.Size; i++ {
					b[at+i] = uint16(val >> uint(16*(p.Size-i-1)))
				}
				return
			}
			at += p.Size
		}
		t.Fatal("official field absent", name)
	}
	put("W", 0xfb2e)
	put("W_SF", 0xffff) // -1234 * 0.1
	put("A_SF", 0xffff)
	put("AL1", 0xfff0)
	put("AL2", 0)
	put("V_SF", 0xffff)
	put("VL1", 2301)
	put("VL2", 0)
	put("Hz", 60000)
	put("Hz_SF", 0xfffd)
	put("TotWh_SF", 0)
	put("TotWhInj", 4294967297)
	put("TotWhAbs", 0)
	put("TotWhInjL2", maxExactTelemetryInteger+1)
	put("TotWhInjL3", 123456789012)
	return b
}
func TestModel701RealReadOnlyChain(t *testing.T) {
	f := fixture(t)
	common := append([]uint16{}, f.Registers[:70]...)
	b := model701Block(t)
	// Unknown control model 704 deliberately skipped; no write capability added.
	f.Registers = append(common, 704, 2, 0, 0, 701, uint16(len(b)))
	f.Registers = append(f.Registers, b...)
	old := make([]uint16, definitions[101].length())
	at := 0
	for _, p := range definitions[101].Group.Points[2:] {
		if p.Name == "W" {
			old[at] = 11
		}
		at += p.Size
	}
	f.Registers = append(f.Registers, 101, uint16(len(old)))
	f.Registers = append(f.Registers, old...)
	f.Registers = append(f.Registers, 65535, 0)
	cfg := startFixture(t, f)
	cfg["max_registers"] = 7
	ds, e := Discover(context.Background(), cfg)
	if e != nil || len(ds) != 1 || !strings.Contains(ds[0].Description, "skipped=[704]") {
		t.Fatalf("bad discovery %v %v", ds, e)
	}
	got, e := Collect(context.Background(), cfg)
	if e != nil {
		t.Fatal(e)
	}
	values := got["unit-1"]
	for name, want := range map[string]float64{
		"m701_1_W": -123.4, "m701_1_AL1": -1.6, "m701_1_AL2": 0, "m701_1_VL1": 230.1, "m701_1_VL2": 0,
		"m701_1_Hz": 60, "m701_1_TotWhInj": 4294967297, "m701_1_TotWhAbs": 0, "m701_1_TotWhInjL3": 123456789012,
		"m101_1_W": 11,
	} {
		v, ok := values[name].(float64)
		if !ok || math.Abs(v-want) > 1e-8 {
			t.Fatalf("%s=%v want %v", name, values[name], want)
		}
	}
	for _, key := range []string{"m701_1_AL3", "m701_1_VL3", "m701_1_TotWhInjL1", "m701_1_TotWhInjL2"} {
		if _, ok := values[key]; ok {
			t.Fatalf("unimplemented or precision-limited field %s emitted", key)
		}
	}
	for key := range values {
		if strings.HasPrefix(key, "m704_") {
			t.Fatal("unsupported control model decoded")
		}
	}
}
func TestModel701UintSentinelsAndPrecision(t *testing.T) {
	for _, tc := range []struct {
		typ   string
		regs  []uint16
		valid bool
		want  float64
	}{
		{"uint32", []uint16{0, 0}, true, 0},
		{"uint32", []uint16{0xffff, 0xffff}, false, 0},
		{"uint32", []uint16{0x8000, 0}, true, 2147483648},
		{"uint64", []uint16{0, 0, 0, 0}, true, 0},
		{"uint64", []uint16{0xffff, 0xffff, 0xffff, 0xffff}, false, 0},
		{"uint64", []uint16{0, 1, 0, 1}, true, 4294967297},
		{"uint64", []uint16{0x1f, 0xffff, 0xffff, 0xffff}, true, float64(maxExactTelemetryInteger)},
		{"uint64", []uint16{0x20, 0, 0, 0}, false, 0},
	} {
		v, ok, e := decodePoint(pointDef{Type: tc.typ, Size: len(tc.regs)}, tc.regs)
		if e != nil || ok != tc.valid || ok && v != tc.want {
			t.Fatalf("%s %v %v %v", tc.typ, v, ok, e)
		}
	}
	for _, tc := range []struct {
		typ string
		n   int
	}{{"uint32", 1}, {"uint64", 3}} {
		if _, _, e := decodePoint(pointDef{Type: tc.typ, Size: tc.n}, make([]uint16, tc.n)); e == nil {
			t.Fatal("wrong width accepted")
		}
	}
	f := fixture(t)
	b := model701Block(t)
	f.Registers = append(append(append([]uint16{}, f.Registers[:70]...), 701, uint16(len(b))), b...)
	f.Registers = append(f.Registers, 65535, 0)
	f.Registers[pointOffset(t, f.Registers, 701, "TotWh_SF")] = 10
	got, e := Collect(context.Background(), startFixture(t, f))
	if e != nil {
		t.Fatal(e)
	}
	if _, ok := got["unit-1"]["m701_1_TotWhInj"]; ok {
		t.Fatal("scaled value beyond exact number range emitted")
	}
	f.Registers[pointOffset(t, f.Registers, 701, "W_SF")] = 0x8000
	got, e = Collect(context.Background(), startFixture(t, f))
	if e != nil {
		t.Fatal(e)
	}
	if _, ok := got["unit-1"]["m701_1_W"]; ok {
		t.Fatal("missing scale factor emitted")
	}
	f.Registers[71] = 152
	if _, e := Collect(context.Background(), startFixture(t, f)); e == nil {
		t.Fatal("truncated 701 accepted")
	}
}
