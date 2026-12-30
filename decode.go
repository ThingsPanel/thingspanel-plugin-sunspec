package main

import (
	"embed"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"math"
	"strings"
)

//go:embed models/model_*.json
var modelFiles embed.FS

type pointDef struct {
	Name   string `json:"name"`
	Type   string `json:"type"`
	Size   int    `json:"size"`
	SF     string `json:"sf"`
	Access string `json:"access"`
}
type modelDef struct {
	ID    int `json:"id"`
	Group struct {
		Points []pointDef `json:"points"`
	} `json:"group"`
}

func (d modelDef) length() int {
	n := -2
	for _, p := range d.Group.Points {
		n += p.Size
	}
	return n
}

var definitions = loadDefinitions()

func loadDefinitions() map[int]modelDef {
	files, err := modelFiles.ReadDir("models")
	if err != nil {
		panic(err)
	}
	out := map[int]modelDef{}
	for _, f := range files {
		raw, err := modelFiles.ReadFile("models/" + f.Name())
		if err != nil {
			panic(err)
		}
		var def modelDef
		if err = json.Unmarshal(raw, &def); err != nil {
			panic(err)
		}
		out[def.ID] = def
	}
	return out
}

// Model 802 uses a fixed 62-register battery base group. Deliberately
// publish only standard monitoring points, never control/setpoint or vendor
// request fields. Other model output is unchanged.
var battery802Monitor = map[string]bool{
	"AHRtg": true, "WHRtg": true, "WChaRteMax": true, "WDisChaRteMax": true, "DisChaRte": true,
	"SoCMax": true, "SoCMin": true, "SoC": true, "DoD": true, "SoH": true, "NCyc": true,
	"ChaSt": true, "LocRemCtl": true, "Hb": true, "Typ": true, "State": true, "Evt1": true, "Evt2": true,
	"V": true, "VMax": true, "VMin": true, "CellVMax": true, "CellVMaxStr": true, "CellVMaxMod": true, "CellVMin": true, "CellVMinStr": true, "CellVMinMod": true, "CellVAvg": true,
	"A": true, "AChaMax": true, "ADisChaMax": true, "W": true,
}

func decodeModel(def modelDef, regs []uint16) (map[string]any, error) {
	raw := map[string]any{}
	offset := 0
	for _, p := range def.Group.Points[2:] {
		if offset+p.Size > len(regs) {
			if p.Type == "pad" {
				break
			}
			return nil, fmt.Errorf("truncated point %s", p.Name)
		}
		v, ok, err := decodePoint(p, regs[offset:offset+p.Size])
		if err != nil {
			return nil, err
		}
		if ok {
			raw[p.Name] = v
		}
		offset += p.Size
	}
	out := map[string]any{}
	for _, p := range def.Group.Points[2:] {
		v, ok := raw[p.Name]
		if !ok || p.Type == "sunssf" || p.Type == "pad" {
			continue
		}
		if def.ID == 802 && (!battery802Monitor[p.Name] || p.Access == "RW") {
			continue
		}
		if p.SF != "" {
			factor, valid := raw[p.SF].(float64)
			if !valid || factor < -10 || factor > 10 {
				continue
			}
			v = v.(float64) * math.Pow10(int(factor))
		}
		if def.ID == 802 && (p.Name == "SoC" || p.Name == "SoCMin" || p.Name == "SoCMax") && (v.(float64) < 0 || v.(float64) > 100) {
			continue
		}
		out[p.Name] = v
	}
	return out, nil
}
func decodePoint(p pointDef, regs []uint16) (any, bool, error) {
	if len(regs) != p.Size || p.Size < 1 {
		return nil, false, fmt.Errorf("invalid point size %s", p.Name)
	}
	if p.Type == "pad" {
		return nil, false, nil
	}
	if p.Type == "string" {
		b := make([]byte, 2*len(regs))
		for i, r := range regs {
			binary.BigEndian.PutUint16(b[2*i:], r)
		}
		s := string(b)
		if end := strings.IndexByte(s, 0); end >= 0 {
			s = s[:end]
		}
		s = strings.TrimSpace(s)
		return s, s != "", nil
	}
	var n float64
	valid := true
	switch p.Type {
	case "uint16", "enum16":
		n = float64(regs[0])
		valid = regs[0] != 0xffff
	case "int16", "sunssf":
		n = float64(int16(regs[0]))
		valid = regs[0] != 0x8000
	case "uint32", "acc32", "bitfield32", "float32":
		if len(regs) != 2 {
			return nil, false, fmt.Errorf("invalid 32-bit point %s", p.Name)
		}
		u := uint32(regs[0])<<16 | uint32(regs[1])
		n = float64(u)
		switch p.Type {
		case "acc32":
			valid = u != 0
		case "uint32", "bitfield32":
			valid = u != 0xffffffff
		case "float32":
			n = float64(math.Float32frombits(u))
			valid = !math.IsNaN(n) && !math.IsInf(n, 0)
		}
	default:
		return nil, false, fmt.Errorf("unsupported embedded point type %s", p.Type)
	}
	return n, valid, nil
}
