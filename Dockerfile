FROM golang:1.26-alpine AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /app .
RUN sh /src/packaging/stage-licenses.sh /src "$(go env GOROOT)" /runtime-licenses
FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /app /app
COPY --from=build /runtime-licenses /licenses
USER 10001:10001
EXPOSE 9001
ENTRYPOINT ["/app"]
