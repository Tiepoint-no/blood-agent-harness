## Blood 0.0.25 Development Loop

1. Always keep `package.blood` pinned to `toolchain: "0.0.25"` and declare only the minimum required `caps`.
2. Run fast static checks first: `blood --frozen check` followed by `blood --frozen lint`.
3. Run pure logic tests in the hermetic VM before native builds: `blood --frozen test --engine vm --skip-tag native`.
4. Run native tests only when filesystem or I/O capabilities are needed: `blood --frozen test --engine native --release`.
5. Keep error types explicit (`priv struct Refused { reason: str }`) and propagate failures with `?` or translate them with `catch { ... }`.
6. Use `@derive(std.Json)` for JSON receipts and `std.json.Cursor.new(text)` for streaming JSON reads.
