package main

import (
	"crypto/subtle"
	"encoding/json"
	"errors"
	"fmt"
	"net/netip"
	"regexp"
	"strings"
)

var idPattern = regexp.MustCompile("^[A-Za-z0-9_-]{1,128}$")
var refPattern = regexp.MustCompile("^[0-9a-f]{64}$")

type ownerConfig struct {
	tenant, ref, source, remote, external string
	target                                map[string]any
}

// The target and all wire parameters are operator-owned, never selected by a callback.
func loadOwner(get func(string) string) (ownerConfig, error) {
	return parseOwner(get("SUNSPEC_OWNER_TENANT_ID"), get("SUNSPEC_OWNER_REFERENCE_SECRET"), get("SUNSPEC_OWNER_TARGET_JSON"), false)
}
func parseOwner(tenant, ref, raw string, fixtureOnly bool) (ownerConfig, error) {
	fail := errors.New("invalid explicit SunSpec owner setup")
	if !idPattern.MatchString(tenant) || !refPattern.MatchString(ref) || strings.Trim(ref, "0") == "" {
		return ownerConfig{}, fail
	}
	var c map[string]any
	if json.Unmarshal([]byte(raw), &c) != nil || len(c) != 7 {
		return ownerConfig{}, fail
	}
	for _, k := range []string{"source_id", "host", "port", "unit_id", "base_address", "timeout_ms", "max_registers"} {
		if _, ok := c[k]; !ok {
			return ownerConfig{}, fail
		}
	}
	host, ok := c["host"].(string)
	ip, e := netip.ParseAddr(host)
	// Only literal RFC1918/ULA or the test-injected loopback. Reject mapped IPv6 and zones.
	if !ok || e != nil || ip.Is4In6() || ip.Zone() != "" || (!ip.IsPrivate() && !(fixtureOnly && ip.IsLoopback())) {
		return ownerConfig{}, fail
	}
	source, ok := c["source_id"].(string)
	if !ok || !idPattern.MatchString(source) {
		return ownerConfig{}, fail
	}
	for _, k := range []string{"port", "unit_id", "base_address", "timeout_ms", "max_registers"} {
		if _, ok := c[k].(float64); !ok {
			return ownerConfig{}, fail
		}
	}
	p, e := parseAccess(c)
	if e != nil {
		return ownerConfig{}, fail
	}
	c["host"] = ip.String()
	remote := fmt.Sprintf("unit-%d", p.unit)
	return ownerConfig{tenant: tenant, ref: ref, source: source, remote: remote, external: deviceNumber(source, remote), target: c}, nil
}
func (o ownerConfig) accepts(v map[string]any) bool {
	ref, ok := v["owner_reference"].(string)
	authorized, _ := v["own_device_authorized"].(bool)
	return o.target != nil && len(v) == 2 && ok && len(ref) == 64 && authorized && subtle.ConstantTimeCompare([]byte(ref), []byte(o.ref)) == 1
}
