// Test-only synthetic FC03 wire fixture. Never runs in production connector.
package main

import (
	"encoding/binary"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net"
	"os"
	"sync"
	"time"
)

type fixture struct {
	Base      int      `json:"base_address"`
	Unit      byte     `json:"unit_id"`
	Registers []uint16 `json:"registers"`
}
type stats struct {
	Connections int `json:"connections"`
	Reads       int `json:"reads"`
	Rejected    int `json:"rejected"`
	NonFC03     int `json:"non_fc03"`
}

var mu sync.Mutex
var count stats

const countPath = "/run/counters/counts.json"

func record(f func(*stats)) {
	mu.Lock()
	defer mu.Unlock()
	f(&count)
	b, e := json.Marshal(count)
	if e != nil {
		panic(e)
	}
	if e = os.WriteFile(countPath+".tmp", b, 0600); e != nil {
		panic(e)
	}
	if e = os.Rename(countPath+".tmp", countPath); e != nil {
		panic(e)
	}
}
func response(f fixture, unit byte, p []byte) ([]byte, bool, bool) {
	if len(p) < 1 {
		return nil, false, false
	}
	if p[0] != 3 {
		return []byte{p[0] | 128, 1}, false, true
	}
	if len(p) != 5 {
		return []byte{131, 3}, false, false
	}
	addr, n := int(binary.BigEndian.Uint16(p[1:3])), int(binary.BigEndian.Uint16(p[3:5]))
	if unit != f.Unit || n < 1 || n > 125 || addr < f.Base || addr+n > f.Base+len(f.Registers) {
		return []byte{131, 2}, false, false
	}
	out := make([]byte, 2+n*2)
	out[0] = 3
	out[1] = byte(n * 2)
	for i, v := range f.Registers[addr-f.Base : addr-f.Base+n] {
		binary.BigEndian.PutUint16(out[2+i*2:], v)
	}
	return out, true, false
}
func serve(c net.Conn, f fixture) {
	defer c.Close()
	record(func(s *stats) { s.Connections++ })
	for {
		c.SetDeadline(time.Now().Add(3 * time.Second))
		h := make([]byte, 7)
		if _, e := io.ReadFull(c, h); e != nil {
			return
		}
		n := int(binary.BigEndian.Uint16(h[4:6]))
		if binary.BigEndian.Uint16(h[2:4]) != 0 || n < 2 || n > 254 {
			record(func(s *stats) { s.Rejected++ })
			return
		}
		p := make([]byte, n-1)
		if _, e := io.ReadFull(c, p); e != nil {
			record(func(s *stats) { s.Rejected++ })
			return
		}
		out, ok, badFC := response(f, h[6], p)
		record(func(s *stats) {
			if ok {
				s.Reads++
			} else {
				s.Rejected++
			}
			if badFC {
				s.NonFC03++
			}
		})
		binary.BigEndian.PutUint16(h[4:6], uint16(len(out)+1))
		if n, e := c.Write(append(h, out...)); e != nil || n != len(h)+len(out) {
			return
		}
	}
}
func main() {
	statsOnly := flag.Bool("counts", false, "read counters")
	path := flag.String("fixture", "/fixture/registers.json", "synthetic capture")
	addr := flag.String("listen", "172.31.219.240:15020", "isolated fixture-only address")
	flag.Parse()
	if *statsOnly {
		b, e := os.ReadFile(countPath)
		if e != nil {
			panic(e)
		}
		fmt.Print(string(b))
		return
	}
	// No arbitrary socket address: actual execution allowed only fixed runner mock peer.
	if *addr != "172.31.219.240:15020" {
		panic("fixture-only address required")
	}
	b, e := os.ReadFile(*path)
	if e != nil {
		panic(e)
	}
	var f fixture
	if json.Unmarshal(b, &f) != nil || f.Base < 0 || f.Base+len(f.Registers) > 65536 || f.Unit == 0 || f.Unit > 247 || len(f.Registers) < 2 || f.Registers[0] != 0x5375 || f.Registers[1] != 0x6e53 {
		panic("invalid synthetic capture")
	}
	record(func(*stats) {})
	ln, e := net.Listen("tcp", *addr)
	if e != nil {
		panic(e)
	}
	defer ln.Close()
	for {
		c, e := ln.Accept()
		if e != nil {
			panic(e)
		}
		go serve(c, f)
	}
}
