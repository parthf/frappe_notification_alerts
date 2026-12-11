# Contributor shortcuts. `make dev` needs no ERPNext: it runs the mock site and the app.
.PHONY: dev mock test build

dev:
	npm install --no-audit --no-fund
	@echo "Mock site: http://localhost:8787  (click Connect this computer there)"
	node mock/server.mjs & MOCK=$$!; trap "kill $$MOCK" EXIT; npx tauri dev

mock:
	node mock/server.mjs

test:
	node --test mock/server.test.mjs
	cargo test --manifest-path src-tauri/Cargo.toml

build:
	npx tauri build
