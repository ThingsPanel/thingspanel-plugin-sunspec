package main

import (
	"context"
	"flag"
	"log/slog"
	"os"
	"os/signal"
	"syscall"

	sdk "github.com/thingspanel/device-connector-sdk-go"
)

func main() {
	probePath := flag.String("probe-config", "", "读取接入点 JSON 配置，执行真实 Modbus TCP 发现和采集后退出")
	flag.Parse()
	if *probePath != "" {
		if err := probe(*probePath, os.Stdout); err != nil {
			slog.Error("SunSpec probe failed", "error", err)
			os.Exit(1)
		}
		return
	}
	info := sdk.FromEnv()
	if info.ServiceIdentifier != "sunspec" || info.InstanceID == "" || info.RuntimeToken == "" || info.BackendURL == "" {
		slog.Error("SunSpec managed runtime identity and backend are required")
		os.Exit(1)
	}
	owner, err := loadOwner(os.Getenv)
	if err != nil {
		slog.Error("SunSpec explicit owner configuration required")
		os.Exit(1)
	}
	h := newHandler(info, owner)
	server := sdk.NewServer(info, h)
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()
	go startReconciliation(ctx, server.Platform(), h)
	if err := server.Run(ctx); err != nil {
		slog.Error("connector stopped", "error", err)
		os.Exit(1)
	}
}
