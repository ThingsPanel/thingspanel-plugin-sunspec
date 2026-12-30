package main

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"sync"
	"time"

	mqtt "github.com/eclipse/paho.mqtt.golang"
	sdk "github.com/thingspanel/device-connector-sdk-go"
)

type handler struct {
	info            sdk.ConnectorInfo
	owner           ownerConfig
	platform        *sdk.PlatformClient
	mu              sync.Mutex
	epoch           uint64
	cancel          context.CancelFunc
	current         scope
	lastBoundAccess string
	readyUntil      time.Time
	denied          bool
	client          mqtt.Client
	reconcile       chan struct{}
	publishOverride func(scope, map[string]any)
}

func newHandler(info sdk.ConnectorInfo, owner ownerConfig) *handler {
	return &handler{info: info, owner: owner, reconcile: make(chan struct{}, 1)}
}
func (h *handler) FormConfigFor(ctx context.Context, req sdk.FormConfigRequest) (sdk.FormConfig, error) {
	if req.FormType == "CFG" {
		return sdk.FormConfig{Schema: map[string]any{"type": "object", "properties": map[string]any{"remote_id": map[string]any{"type": "string"}, "device_number": map[string]any{"type": "string"}}, "required": []string{"remote_id", "device_number"}}}, nil
	}
	return h.FormConfig(ctx)
}
func (h *handler) RawFormDataFor(_ context.Context, req sdk.FormConfigRequest) (any, bool, error) {
	if req.FormType == "VCRT" {
		return map[string]any{}, true, nil
	}
	return nil, false, nil
}
func (h *handler) FormConfig(context.Context) (sdk.FormConfig, error) {
	return sdk.FormConfig{Schema: map[string]any{"type": "object", "title": "SunSpec 自有设备接入", "properties": map[string]any{"owner_reference": map[string]any{"type": "string", "title": "管理员提供的随机接入引用", "inputType": "password"}, "own_device_authorized": map[string]any{"type": "boolean", "title": "确认设备及私有网络访问已授权", "default": false}}, "required": []string{"owner_reference", "own_device_authorized"}}, UISchema: map[string]any{"owner_reference": map[string]any{"ui:widget": "password"}}}, nil
}
func (h *handler) ListDevices(_ context.Context, req sdk.DeviceListRequest) (sdk.DeviceListResponse, error) {
	var v map[string]any
	if json.Unmarshal([]byte(req.Voucher), &v) != nil || !h.owner.accepts(v) {
		return sdk.DeviceListResponse{}, errors.New("invalid owner reference")
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	// No real identity, serial, endpoint, or metrics escape the legacy callback.
	if h.denied || h.current.access == "" || time.Now().After(h.readyUntil) {
		return sdk.DeviceListResponse{List: []sdk.DiscoveredDevice{}}, nil
	}
	list := []sdk.DiscoveredDevice{}
	if req.Page <= 1 {
		list = append(list, sdk.DiscoveredDevice{DeviceName: "SunSpec authorized unit", DeviceNumber: h.owner.external, Description: "Authorized local SunSpec monitoring", ProtocolConfig: marshal(map[string]string{"remote_id": h.owner.remote, "device_number": h.owner.external})})
	}
	return sdk.DeviceListResponse{Total: 1, List: list}, nil
}
func (h *handler) hint() {
	h.invalidate()
	select {
	case h.reconcile <- struct{}{}:
	default:
	}
}
func (h *handler) OnDeviceAdd(context.Context, sdk.DeviceAddRequest) error { h.hint(); return nil }
func (h *handler) OnConfigUpdate(context.Context, sdk.ConfigUpdateRequest) error {
	h.hint()
	return nil
}
func (h *handler) OnDeviceDelete(context.Context, sdk.DeviceDeleteRequest) error {
	h.hint()
	return nil
}
func (h *handler) OnEvent(context.Context, sdk.EventNotification) error { h.hint(); return nil }
func (h *handler) clearLocked() {
	h.current = scope{}
	h.readyUntil = time.Time{}
	if h.client != nil {
		h.client.Disconnect(0)
		h.client = nil
	}
}
func (h *handler) clear(epoch uint64) {
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.epoch == epoch {
		h.clearLocked()
	}
}
func (h *handler) invalidate() {
	h.mu.Lock()
	defer h.mu.Unlock()
	h.epoch++
	if h.cancel != nil {
		h.cancel()
	}
	h.clearLocked()
}
func value(m map[string]any, k string) string { s, _ := m[k].(string); return s }
func marshal(v any) string                    { b, _ := json.Marshal(v); return string(b) }
func clone(m map[string]any) map[string]any {
	out := map[string]any{}
	for k, v := range m {
		out[k] = v
	}
	return out
}
func deviceNumber(source, id string) string {
	digest := sha256.Sum256([]byte(marshal([]string{"sunspec", source, id})))
	return fmt.Sprintf("tp-%x", digest[:14])
}

type Device struct{ ID, Name, Description string }

// Connect outside the lock. Validate fresh authenticated scope again immediately before each publish.
func (h *handler) publish(ctx context.Context, epoch uint64, s scope, data map[string]any) {
	if h.publishOverride != nil {
		h.mu.Lock()
		defer h.mu.Unlock()
		if h.epoch == epoch && h.current == s && ctx.Err() == nil && !h.denied {
			h.publishOverride(s, data)
		}
		return
	}
	if h.info.MQTTBroker == "" {
		return
	}
	h.mu.Lock()
	c := h.client
	h.mu.Unlock()
	if c == nil || !c.IsConnected() {
		opts := mqtt.NewClientOptions().AddBroker(h.info.MQTTBroker).SetClientID("sunspec-" + s.id).SetUsername(s.token).SetPassword(s.password).SetConnectTimeout(5 * time.Second).SetAutoReconnect(false)
		c = mqtt.NewClient(opts)
		tok := c.Connect()
		if !tok.WaitTimeout(5*time.Second) || tok.Error() != nil {
			c.Disconnect(0)
			return
		}
		h.mu.Lock()
		if h.epoch != epoch || h.current != s || ctx.Err() != nil || h.denied {
			h.mu.Unlock()
			c.Disconnect(0)
			return
		}
		h.client = c
		h.mu.Unlock()
	}
	payload, e := json.Marshal(data)
	if e != nil {
		return
	}
	for _, msg := range []struct {
		topic   string
		payload []byte
	}{{"devices/telemetry", payload}, {"devices/status/" + s.id, []byte("1")}} {
		fresh, e := h.fetch(ctx)
		if e != nil || fresh != s {
			h.clear(epoch)
			return
		}
		h.mu.Lock()
		if h.epoch != epoch || h.current != s || ctx.Err() != nil || h.denied {
			h.mu.Unlock()
			return
		}
		t := c.Publish(msg.topic, 0, false, msg.payload)
		h.mu.Unlock()
		if !t.WaitTimeout(5*time.Second) || t.Error() != nil {
			return
		}
	}
}
