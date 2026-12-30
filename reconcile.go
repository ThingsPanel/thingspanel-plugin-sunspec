package main

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"time"

	sdk "github.com/thingspanel/device-connector-sdk-go"
)

type platformAccess struct {
	ID              string           `json:"id"`
	Tenant          string           `json:"tenant_id"`
	ServicePluginID string           `json:"service_plugin_id"`
	Voucher         json.RawMessage  `json:"voucher"`
	Devices         []platformDevice `json:"devices"`
}
type platformDevice struct {
	ID       string          `json:"id"`
	Tenant   string          `json:"tenant_id"`
	AccessID string          `json:"service_access_id"`
	Number   string          `json:"device_number"`
	Enabled  string          `json:"is_enabled"`
	Active   string          `json:"activate_flag"`
	Protocol json.RawMessage `json:"protocol_config"`
	Voucher  json.RawMessage `json:"voucher"`
}
type scope struct{ access, service, id, number, token, password string }

func object(raw json.RawMessage) map[string]any {
	var s string
	if json.Unmarshal(raw, &s) == nil {
		raw = []byte(s)
	}
	var out map[string]any
	if json.Unmarshal(raw, &out) != nil {
		return nil
	}
	return out
}
func actualNumber(tenant, access, external string) string {
	d := sha256.Sum256([]byte(tenant + ":" + access + ":" + external))
	return fmt.Sprintf("svc-%x", d[:16])
}

func (h *handler) fetch(ctx context.Context) (scope, error) {
	if h.platform == nil || h.info.ServiceIdentifier != "sunspec" || h.info.InstanceID == "" || h.info.RuntimeToken == "" || h.owner.target == nil {
		return scope{}, errors.New("managed owner identity unavailable")
	}
	raw, e := h.platform.ServiceAccessList(ctx)
	if e != nil {
		if sdk.IsAuthFailure(e) {
			h.mu.Lock()
			h.denied = true
			h.mu.Unlock()
		}
		return scope{}, e
	}
	// CE returns null for no rows; never treat as valid scope.
	var rows []platformAccess
	if e = json.Unmarshal(raw, &rows); e != nil {
		return scope{}, errors.New("invalid access list")
	}
	var chosen *platformAccess
	for i := range rows {
		a := &rows[i]
		if a.Tenant != h.owner.tenant || !h.owner.accepts(object(a.Voucher)) {
			continue
		}
		if !idPattern.MatchString(a.ID) || !idPattern.MatchString(a.ServicePluginID) || chosen != nil {
			return scope{}, errors.New("ambiguous owner access")
		}
		chosen = a
	}
	if chosen == nil {
		return scope{}, nil
	}
	out := scope{access: chosen.ID, service: chosen.ServicePluginID}
	var bound bool
	for _, d := range chosen.Devices {
		if d.Tenant != h.owner.tenant || d.AccessID != chosen.ID || d.Enabled != "enabled" || d.Active != "active" {
			return scope{}, errors.New("invalid device scope or inactive binding")
		}
		p := object(d.Protocol)
		if len(p) != 2 || value(p, "remote_id") != h.owner.remote || value(p, "device_number") != h.owner.external {
			return scope{}, errors.New("invalid external binding identity")
		}
		if bound || !idPattern.MatchString(d.ID) || d.Number != actualNumber(h.owner.tenant, chosen.ID, h.owner.external) {
			return scope{}, errors.New("invalid or ambiguous owner binding")
		}
		v := object(d.Voucher)
		token, ok := v["username"].(string)
		pass, _ := v["password"].(string)
		if !ok || token == "" {
			return scope{}, errors.New("missing bound device credentials")
		}
		out.id, out.number, out.token, out.password = d.ID, d.Number, token, pass
		bound = true
	}
	return out, nil
}
func (h *handler) reconcileAndPoll(ctx context.Context) {
	// All work serialized by the runtime worker; callbacks only invalidate and enqueue.
	h.mu.Lock()
	if h.denied {
		h.mu.Unlock()
		return
	}
	epoch := h.epoch
	call, cancel := context.WithTimeout(ctx, 15*time.Second)
	h.cancel = cancel
	h.mu.Unlock()
	defer func() { cancel(); h.mu.Lock(); h.cancel = nil; h.mu.Unlock() }()
	s, e := h.fetch(call)
	if e != nil {
		h.clear(epoch)
		if sdk.IsAuthFailure(e) {
			h.mu.Lock()
			h.denied = true
			h.mu.Unlock()
		}
		slog.Warn("SunSpec managed owner authorization unavailable")
		return
	}
	if s.access == "" {
		h.clear(epoch)
		return
	}
	h.mu.Lock()
	if h.epoch != epoch || h.denied || call.Err() != nil {
		h.mu.Unlock()
		return
	}
	if s.id == "" && h.lastBoundAccess == s.access {
		h.clearLocked()
		h.mu.Unlock()
		return
	}
	if s.id != "" {
		h.lastBoundAccess = s.access
	}
	if h.current != s {
		h.clearLocked()
		h.current = s
	}
	h.mu.Unlock()
	// Discovery is performed only after authenticated owner snapshot; the public callback never dials.
	if s.id == "" {
		ds, e := Discover(call, h.owner.target)
		if e != nil || len(ds) != 1 || ds[0].ID != h.owner.remote {
			h.clear(epoch)
			return
		}
		fresh, e := h.fetch(call)
		if e != nil || fresh != s {
			h.clear(epoch)
			return
		}
		h.mu.Lock()
		if h.epoch == epoch && call.Err() == nil && !h.denied {
			h.readyUntil = time.Now().Add(15 * time.Second)
		}
		h.mu.Unlock()
		return
	}
	readings, e := Collect(call, h.owner.target)
	if e != nil || len(readings[h.owner.remote]) == 0 {
		h.clear(epoch)
		return
	}
	fresh, e := h.fetch(call)
	if e != nil || fresh != s {
		h.clear(epoch)
		return
	}
	h.mu.Lock()
	if h.epoch != epoch || h.denied || call.Err() != nil || h.current != s {
		h.mu.Unlock()
		return
	}
	h.readyUntil = time.Now().Add(15 * time.Second)
	h.mu.Unlock()
	h.publish(call, epoch, s, readings[h.owner.remote])
}
func startReconciliation(ctx context.Context, p *sdk.PlatformClient, h *handler) {
	h.platform = p
	ticker := time.NewTicker(10 * time.Second)
	defer ticker.Stop()
	defer h.invalidate()
	for {
		h.mu.Lock()
		denied := h.denied
		h.mu.Unlock()
		if denied {
			return
		}
		h.reconcileAndPoll(ctx)
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		case <-h.reconcile:
		}
	}
}
