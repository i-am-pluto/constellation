#!/bin/sh
# Static binaries for Linux and macOS in dist/.
set -eu
cd "$(dirname "$0")"
for os in linux darwin; do
	for arch in amd64 arm64; do
		CGO_ENABLED=0 GOOS=$os GOARCH=$arch go build -trimpath -ldflags='-s -w' -o "dist/cstl-$os-$arch" ./cmd/cstl
	done
done
