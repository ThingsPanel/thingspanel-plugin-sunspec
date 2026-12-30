package main

import (
	"context"
	"fmt"
	sdk "github.com/thingspanel/device-connector-sdk-go"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func fixtureOwner(t *testing.T) ownerConfig {
	cfg := startFixture(t, fixture(t))
	cfg["source_id"] = "synthetic"
	cfg["base_address"] = 40000
	cfg["max_registers"] = 125
	o, e := parseOwner("tenant-a", strings.Repeat("a", 64), marshal(cfg), true)
	if e != nil {
		t.Fatal(e)
	}
	return o
}
func TestSecureRuntimeOwnerAndCallbacks(t *testing.T) {
	o := fixtureOwner(t)
	p := marshal(map[string]any{"remote_id": o.remote, "device_number": o.external})
	v := marshal(map[string]any{"owner_reference": o.ref, "own_device_authorized": true})
	d := map[string]any{"id": "dev1", "tenant_id": o.tenant, "service_access_id": "access1", "device_number": actualNumber(o.tenant, "access1", o.external), "is_enabled": "enabled", "activate_flag": "active", "protocol_config": p, "voucher": `{"username":"unit"}`}
	row := map[string]any{"id": "access1", "tenant_id": o.tenant, "service_plugin_id": "plugin1", "voucher": v, "devices": []any{}}
	var body atomic.Value
	body.Store(marshal([]any{row}))
	var status atomic.Int64
	status.Store(200)
	var calls atomic.Int64
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/v1/plugin/service/access/list" || r.Header.Get("Authorization") != "Bearer synthetic" || r.Method != "POST" {
			t.Error("missing SDK auth")
			w.WriteHeader(401)
			return
		}
		calls.Add(1)
		w.WriteHeader(int(status.Load()))
		fmt.Fprintf(w, `{"data":%s}`, body.Load())
	}))
	defer srv.Close()
	info := sdk.ConnectorInfo{ServiceIdentifier: "sunspec", InstanceID: "instance-1", RuntimeToken: "synthetic", BackendURL: srv.URL}
	h := newHandler(info, o)
	h.platform = sdk.NewPlatformClient(info, nil)
	ctx := context.Background()
	published := 0
	h.publishOverride = func(s scope, data map[string]any) {
		if s.id != "dev1" || s.token != "unit" || len(data) == 0 {
			t.Error("wrong binding publication")
		}
		published++
	}
	bad := sdk.DeviceAddRequest{DeviceID: "evil", AccessToken: "bad", DeviceConfig: map[string]any{"host": "8.8.8.8"}}
	_ = h.OnDeviceAdd(ctx, bad)
	if calls.Load() != 0 || h.current.access != "" {
		t.Fatal("callback authorized/dialed")
	}
	h.reconcileAndPoll(ctx)
	if published != 0 || h.current.access != "access1" {
		t.Fatal("discovery didn't establish proper scope")
	}
	n := calls.Load()
	out, e := h.ListDevices(ctx, sdk.DeviceListRequest{Voucher: v, Page: 1})
	if e != nil || out.Total != 1 || out.List[0].ProtocolConfig != p || calls.Load() != n {
		t.Fatal("cached discovery must be generic/no I/O")
	}
	if _, e = h.ListDevices(ctx, sdk.DeviceListRequest{Voucher: `{"host":"8.8.8.8"}`}); e == nil {
		t.Fatal("arbitrary target accepted")
	}
	row["devices"] = []any{d}
	body.Store(marshal([]any{row}))
	h.reconcileAndPoll(ctx)
	if published != 1 {
		t.Fatal("valid poll missing")
	}
	_ = h.OnConfigUpdate(ctx, sdk.ConfigUpdateRequest{DeviceID: "dev1", DeviceConfig: map[string]any{"host": "8.8.8.8"}})
	if h.current.access != "" {
		t.Fatal("hint did not clear scope")
	}
	h.reconcileAndPoll(ctx)
	if published != 2 {
		t.Fatal("hint overrode authentic config")
	}
	d["tenant_id"] = "foreign"
	body.Store(marshal([]any{row}))
	h.reconcileAndPoll(ctx)
	if published != 2 || h.current.access != "" {
		t.Fatal("cross-tenant binding")
	}
	d["tenant_id"] = o.tenant
	d["device_number"] = "forged"
	body.Store(marshal([]any{row}))
	h.reconcileAndPoll(ctx)
	if published != 2 || h.current.access != "" {
		t.Fatal("forged platform number")
	}
	d["device_number"] = actualNumber(o.tenant, "access1", o.external)
	body.Store(marshal([]any{row}))
	h.reconcileAndPoll(ctx)
	if published != 3 {
		t.Fatal("valid recovery failed")
	}
	row["devices"] = []any{}
	body.Store(marshal([]any{row}))
	before := calls.Load()
	h.reconcileAndPoll(ctx)
	if published != 3 || h.current.access != "" || calls.Load() != before+1 {
		t.Fatal("unbound access re-discovered")
	}
	row["devices"] = []any{d}
	body.Store(marshal([]any{row}))
	status.Store(500)
	h.reconcileAndPoll(ctx)
	if h.current.access != "" || published != 3 {
		t.Fatal("transport error retained access")
	}
	status.Store(200)
	body.Store("[]")
	h.reconcileAndPoll(ctx)
	if h.current.access != "" || published != 3 {
		t.Fatal("revoked binding retained")
	}
	form, e := h.FormConfig(ctx)
	if e != nil || len(form.Schema["properties"].(map[string]any)) != 2 {
		t.Fatal("unsafe public fields")
	}
}
func TestOwnerRejectsUnapprovedTargets(t *testing.T) {
	for _, host := range []string{"localhost", "example.org", "8.8.8.8", "127.0.0.1", "169.254.169.254", "::1", "::ffff:192.168.1.2", "fe80::1%eth0", "0.0.0.0"} {
		cfg := map[string]any{"source_id": "source", "host": host, "port": 502, "unit_id": 1, "base_address": 40000, "timeout_ms": 500, "max_registers": 125}
		if _, e := parseOwner("tenant", strings.Repeat("a", 64), marshal(cfg), false); e == nil {
			t.Fatalf("accepted %s", host)
		}
	}
	for _, host := range []string{"192.168.1.2", "10.1.2.3", "172.16.1.1", "fd00::1"} {
		cfg := map[string]any{"source_id": "source", "host": host, "port": 502, "unit_id": 1, "base_address": 40000, "timeout_ms": 500, "max_registers": 125}
		if _, e := parseOwner("tenant", strings.Repeat("a", 64), marshal(cfg), false); e != nil {
			t.Fatalf("rejected %s", host)
		}
	}
}
func TestOwnerRevocationBetweenPollAndPublish(t *testing.T) {
	o := fixtureOwner(t)
	v := marshal(map[string]any{"owner_reference": o.ref, "own_device_authorized": true})
	d := map[string]any{"id": "dev1", "tenant_id": o.tenant, "service_access_id": "access1", "device_number": actualNumber(o.tenant, "access1", o.external), "is_enabled": "enabled", "activate_flag": "active", "protocol_config": marshal(map[string]string{"remote_id": o.remote, "device_number": o.external}), "voucher": `{"username":"unit"}`}
	row := map[string]any{"id": "access1", "tenant_id": o.tenant, "service_plugin_id": "plugin1", "voucher": v, "devices": []any{d}}
	var calls atomic.Int64
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if calls.Add(1) == 1 {
			fmt.Fprintf(w, `{"data":%s}`, marshal([]any{row}))
			return
		}
		fmt.Fprint(w, `{"data":[]}`)
	}))
	defer srv.Close()
	info := sdk.ConnectorInfo{ServiceIdentifier: "sunspec", InstanceID: "instance", RuntimeToken: "synthetic", BackendURL: srv.URL}
	h := newHandler(info, o)
	h.platform = sdk.NewPlatformClient(info, nil)
	h.publishOverride = func(scope, map[string]any) { t.Fatal("published after revocation") }
	h.reconcileAndPoll(context.Background())
	if calls.Load() != 2 || h.current.access != "" {
		t.Fatal("failed fresh post-poll revocation")
	}
}

func TestCallbackCancelsAuthenticatedInFlight(t *testing.T) {
	o := fixtureOwner(t)
	entered := make(chan struct{})
	exited := make(chan struct{})
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		close(entered)
		select {
		case <-r.Context().Done():
			close(exited)
		case <-time.After(3 * time.Second):
		}
	}))
	defer srv.Close()
	info := sdk.ConnectorInfo{ServiceIdentifier: "sunspec", InstanceID: "instance", RuntimeToken: "synthetic", BackendURL: srv.URL}
	h := newHandler(info, o)
	h.platform = sdk.NewPlatformClient(info, nil)
	done := make(chan struct{})
	go func() { h.reconcileAndPoll(context.Background()); close(done) }()
	<-entered
	_ = h.OnDeviceDelete(context.Background(), sdk.DeviceDeleteRequest{DeviceID: "untrusted"})
	select {
	case <-done:
	case <-time.After(2 * time.Second):
		t.Fatal("callback did not cancel inflight authorization")
	}
	select {
	case <-exited:
	case <-time.After(2 * time.Second):
		t.Fatal("SDK request did not cancel")
	}
	if h.current.access != "" {
		t.Fatal("callback authorized a device")
	}
}
