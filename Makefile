# leynos: Check the stable CLI, library, and testing utility packages here;
# compiler-private workspaces retain their upstream toolchain-specific CI.
CARGO_PACKAGES := -p cargo-dylint -p dylint -p dylint_testing

.PHONY: check-fmt lint typecheck test spelling markdownlint nixie owned-markdown

check-fmt:
	cargo +nightly fmt --all -- --check

lint:
	cargo clippy $(CARGO_PACKAGES) --all-targets --all-features -- -D warnings

typecheck:
	cargo check $(CARGO_PACKAGES) --all-targets --all-features

test:
	# Library and binary unit tests only. Some of them install toolchain components, and parallel
	# installs into one RUSTUP_HOME collide, so they run one at a time.
	cargo test $(CARGO_PACKAGES) --lib --bins -- --test-threads=1

UV ?= uv
UV_ENV = UV_CACHE_DIR=.uv-cache UV_TOOL_DIR=.uv-tools
MDLINT ?= $(shell command -v markdownlint-cli2 2>/dev/null || printf '%s' "$$HOME/.bun/bin/markdownlint-cli2")
NIXIE ?= nixie
TYPOS_CONFIG_BUILDER_VERSION ?= v0.1.3
TYPOS_CONFIG_BUILDER = $(UV_ENV) $(UV) tool run --python 3.14 --from \
	'git+https://github.com/leynos/typos-config-builder@$(TYPOS_CONFIG_BUILDER_VERSION)' \
	typos-config-builder

# The Markdown the fork maintains. The rest follows upstream
# (`trailofbits/dylint`) and is not rewritten, so that merges stay clean.
OWNED_MARKDOWN = AGENTS.md docs/contents.md docs/users-guide.md \
	docs/developers-guide.md docs/dylint_binaries.md \
	docs/nightly_compatibility.md docs/documentation-style-guide.md

spelling:
	$(TYPOS_CONFIG_BUILDER) gate --repository .

owned-markdown: ## Check that every document in OWNED_MARKDOWN exists
	@for file in $(OWNED_MARKDOWN); do \
		test -f "$$file" || { echo "OWNED_MARKDOWN names a missing file: $$file" >&2; exit 1; }; \
	done

markdownlint: spelling owned-markdown
	$(MDLINT) $(OWNED_MARKDOWN)

nixie: owned-markdown
	$(NIXIE) --no-sandbox $(OWNED_MARKDOWN)
