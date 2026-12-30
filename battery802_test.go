package main

import (
	"context"
	"encoding/json"
	"github.com/ThingsPanel/thingspanel-plugin-sunspec/internal/modbussim"
	"math"
	"os"
	"reflect"
	"strings"
	"testing"
)

// Wire offsets are independently fixed to the SunSpec model_802 at the pinned
// official JSON revision, not derived from the decoder under test.
func batteryRegisters(soc uint16) []uint16 {
	b := make([]uint16, 62)
	// Set all ordinary uint16 values to the unimplemented sentinel, then
	// explicitly fill signed, uint32 and scale factor positions.
	for i := range b {
		b[i] = 0xffff
	}
	b[42] = 0x8000
	b[45] = 0x8000
	b[47] = 0x8000
	for i := 50; i < 62; i++ {
		b[i] = 0x8000
	}
	b[0], b[50] = 1250, 0xffff  // 125 Ah
	b[1], b[51] = 16000, 0      // 16 kWh in Wh
	b[4], b[53] = 17, 0xfffe    // daily self-discharge of 0.17% WHRtg
	b[9], b[54] = soc, 0xffff   // percentage raw tenths
	b[10], b[55] = 1150, 0xffff // DoD may exceed 100%, do not clamp.
	b[11], b[56] = 980, 0xffff
	b[12], b[13] = 0x0001, 0x0002             // NCyc: 65538 (big-endian, ordinary uint32).
	b[15], b[16] = 1, 0                       // read-only local/remote enum plus valid zero heartbeat counter
	b[24], b[25] = 0, 0                       // legit zero event
	b[26], b[27] = 0xffff, 0xffff             // unimplemented event
	b[32], b[57] = 4012, 0xffff               // volts
	b[35], b[38], b[58] = 4150, 3240, 0xfffd  // cell volts
	b[36], b[37], b[39], b[40] = 2, 13, 4, 17 // unscaled string/module location indices
	b[42], b[59] = uint16(65536-123), 0xffff
	b[45], b[61] = uint16(65536-2345), 0
	// Nonzero control/setpoint/request values must not surface.
	b[7], b[8], b[17], b[18], b[46], b[47], b[48], b[49] = 111, 222, 5, 1, 2, 350, 3, 4
	b[22], b[23] = 0x1234, 0x5678
	return b
}

func TestBattery802StandardMonitoringOverTCP(t *testing.T) {
	if definitions[802].length() != 62 {
		t.Fatal("unexpected definition size")
	}
	f := fixture(t)
	common := append([]uint16{}, f.Registers[:70]...)
	f.Registers = append(common, 802, 62)
	f.Registers = append(f.Registers, batteryRegisters(623)...)
	f.Registers = append(f.Registers, 65001, 2, 7, 8) // unknown remains skipped
	f.Registers = append(f.Registers, 802, 62)
	second := batteryRegisters(0)
	second[12], second[13] = 0, 0 // zero cycles are real
	second[45] = 0                // zero power is real
	second[4], second[15], second[16], second[36], second[37], second[39], second[40] = 0xffff, 0xffff, 0xffff, 0xffff, 0xffff, 0xffff, 0xffff
	f.Registers = append(f.Registers, second...)
	f.Registers = append(f.Registers, 65535, 0)
	raw, e := os.Open("testdata/battery802-registers.json")
	if e != nil {
		t.Fatal(e)
	}
	static, e := modbussim.Load(raw)
	raw.Close()
	if e != nil || !reflect.DeepEqual(static, f) {
		t.Fatal("static fixture drift")
	}
	cfg := startFixture(t, f)
	cfg["max_registers"] = 7 // forces split read.
	dev, e := Discover(context.Background(), cfg)
	if e != nil || len(dev) != 1 || !strings.Contains(dev[0].Description, "802") || !strings.Contains(dev[0].Description, "skipped=[65001]") {
		t.Fatalf("discovery: %v %v", dev, e)
	}
	out, e := Collect(context.Background(), cfg)
	if e != nil {
		t.Fatal(e)
	}
	got := out[dev[0].ID]
	want := map[string]float64{"m802_1_AHRtg": 125, "m802_1_WHRtg": 16000, "m802_1_DisChaRte": 0.17, "m802_1_LocRemCtl": 1, "m802_1_Hb": 0, "m802_1_CellVMax": 4.15, "m802_1_CellVMin": 3.24, "m802_1_CellVMaxStr": 2, "m802_1_CellVMaxMod": 13, "m802_1_CellVMinStr": 4, "m802_1_CellVMinMod": 17, "m802_1_SoC": 62.3, "m802_1_DoD": 115, "m802_1_SoH": 98, "m802_1_NCyc": 65538, "m802_1_Evt1": 0, "m802_1_V": 401.2, "m802_1_A": -12.3, "m802_1_W": -2345, "m802_2_SoC": 0, "m802_2_NCyc": 0, "m802_2_W": 0}
	rawExpected, e := os.ReadFile("testdata/battery802-expected-subset.json")
	var staticExpected map[string]float64
	if e != nil || json.Unmarshal(rawExpected, &staticExpected) != nil || !reflect.DeepEqual(staticExpected, want) {
		t.Fatal("static expected fixture drift")
	}
	for k, v := range want {
		x, ok := got[k].(float64)
		if !ok || math.Abs(x-v) > 1e-8 {
			t.Fatalf("%s: %v want %v", k, got[k], v)
		}
	}
	for _, p := range []string{"DisChaRte", "LocRemCtl", "Hb", "CellVMaxStr", "CellVMaxMod", "CellVMinStr", "CellVMinMod"} {
		if _, ok := got["m802_2_"+p]; ok {
			t.Fatalf("unimplemented %s leaked", p)
		}
	}
	for k := range got {
		for _, suffix := range []string{"SocRsvMax", "SoCRsvMin", "CtrlHb", "AlmRst", "ReqInvState", "ReqW", "SetOp", "SetInvState", "WarrDt", "EvtVnd1", "EvtVnd2", "StateVnd", "Evt2", "SoC_SF"} {
			if strings.HasPrefix(k, "m802_") && strings.HasSuffix(k, "_"+suffix) {
				t.Fatalf("control, vendor or invalid value leaked: %s", k)
			}
		}
	}
}

func TestBattery802MissingAndMalformed(t *testing.T) {
	for _, tc := range []struct {
		name string
		edit func([]uint16)
	}{
		{"unimplemented", func(b []uint16) { b[9] = 0xffff; b[12], b[13] = 0xffff, 0xffff; b[45] = 0x8000 }},
		{"invalid scale", func(b []uint16) { b[54] = 0x8000; b[12], b[13] = 0xffff, 0xffff; b[61] = 11 }},
		{"out of range SoC", func(b []uint16) { b[9] = 1001; b[12], b[13] = 0xffff, 0xffff; b[45] = 0x8000 }},
	} {
		t.Run(tc.name, func(t *testing.T) {
			b := batteryRegisters(623)
			tc.edit(b)
			v, e := decodeModel(definitions[802], b)
			if e != nil {
				t.Fatal(e)
			}
			for _, p := range []string{"SoC", "NCyc", "W"} {
				if _, ok := v[p]; ok {
					t.Fatalf("unexpected %s", p)
				}
			}
			if v["Evt1"] != float64(0) {
				t.Fatal("valid zero lost")
			}
		})
	}
	for _, n := range []int{22, 61, 63} {
		f := fixture(t)
		f.Registers = append(append([]uint16{}, f.Registers[:70]...), 802, uint16(n))
		f.Registers = append(f.Registers, make([]uint16, n)...)
		f.Registers = append(f.Registers, 65535, 0)
		v, e := Collect(context.Background(), startFixture(t, f))
		if e == nil || v != nil || !strings.Contains(e.Error(), "802 unsupported length") {
			t.Fatalf("wrong length %d accepted: %v %v", n, v, e)
		}
	}
}
func TestBattery802Uint32Sentinel(t *testing.T) {
	for _, tc := range []struct {
		r     []uint16
		value float64
		valid bool
	}{{[]uint16{0x12, 0x34}, 1179700, true}, {[]uint16{0, 0}, 0, true}, {[]uint16{0xffff, 0xffff}, 4294967295, false}} {
		v, valid, e := decodePoint(pointDef{Name: "NCyc", Type: "uint32", Size: 2}, tc.r)
		if e != nil || valid != tc.valid || !reflect.DeepEqual(v, tc.value) {
			t.Fatalf("%v %v %v", v, valid, e)
		}
	}
}

func TestBattery802DiagnosticLocationsIndependentScale(t *testing.T) {
	b := batteryRegisters(623)
	b[53], b[58] = 0x8000, 0x8000 // scales unavailable
	b[15], b[16] = 0, 0           // genuine zero enum/counter distinct from sentinel
	v, e := decodeModel(definitions[802], b)
	if e != nil {
		t.Fatal(e)
	}
	for _, p := range []string{"DisChaRte", "CellVMax", "CellVMin"} {
		if _, ok := v[p]; ok {
			t.Fatalf("invalid scale %s", p)
		}
	}
	for k, w := range map[string]float64{"LocRemCtl": 0, "Hb": 0, "CellVMaxStr": 2, "CellVMaxMod": 13, "CellVMinStr": 4, "CellVMinMod": 17} {
		if v[k] != w {
			t.Fatalf("%s: %v want %v", k, v[k], w)
		}
	}
}

// Fill every standard point with independently chosen valid register values.
// Assert the exact complete 32-point monitoring set, not only a sample.
func TestBattery802All32ReadOnlyPoints(t *testing.T) {
	b := make([]uint16, 62)
	for i := 0; i < 50; i++ {
		b[i] = uint16(i + 1)
	}
	// Scale factor fields 50..61 are zero; uint32 registers 12/13,24/25,
	// 26/27 are deliberately different to exercise register order.
	expected := map[string]any{
		"AHRtg": float64(1), "WHRtg": float64(2), "WChaRteMax": float64(3), "WDisChaRteMax": float64(4), "DisChaRte": float64(5),
		"SoCMax": float64(6), "SoCMin": float64(7), "SoC": float64(10), "DoD": float64(11), "SoH": float64(12),
		"NCyc": float64(13*65536 + 14), "ChaSt": float64(15), "LocRemCtl": float64(16), "Hb": float64(17), "Typ": float64(20), "State": float64(21),
		"Evt1": float64(25*65536 + 26), "Evt2": float64(27*65536 + 28),
		"V": float64(33), "VMax": float64(34), "VMin": float64(35), "CellVMax": float64(36), "CellVMaxStr": float64(37), "CellVMaxMod": float64(38),
		"CellVMin": float64(39), "CellVMinStr": float64(40), "CellVMinMod": float64(41), "CellVAvg": float64(42),
		"A": float64(43), "AChaMax": float64(44), "ADisChaMax": float64(45), "W": float64(46),
	}
	out, e := decodeModel(definitions[802], b)
	if e != nil || len(expected) != 32 || !reflect.DeepEqual(out, expected) {
		t.Fatalf("unexpected 802 whitelist: %v %v", out, e)
	}
}
