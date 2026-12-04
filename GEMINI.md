# Dragons-BotV4 (C# / .NET 10) — Agent Guidelines (`GEMINI.md`)

Dragons-BotV4 is a modular Discord bot and web API platform built with **C# / .NET 10 (LTS)**, **DisCatSharp**, **ASP.NET Core Minimal APIs**, and **Entity Framework Core 10** (PostgreSQL + switchable SQLite provider).

---

## 1. Architecture & Solution Structure (`DragonsDev.slnx`)

Root namespace: **`DragonsDev`** (avoid naming any class identical to a namespace segment, e.g. never name a class `Bot` or `Api`).

- **`src/DragonsDev.Core`**:
  - Pure domain entities (`Entities/`), enums (`Enums/`), repository/service contracts (`Abstractions/`), and application services (`Services/`).
  - Must **never** reference DisCatSharp, EF Core, or ASP.NET Core.
- **`src/DragonsDev.Infrastructure`**:
  - EF Core `AppDbContext`, switchable database providers (`PostgreSQL` via Npgsql / `Sqlite`), repositories (`Repositories/`), and DI registration (`DependencyInjection.cs`).
  - **Strict `IDbContextFactory<AppDbContext>` rule**: Never inject a scoped `AppDbContext` directly into Discord event handlers, singletons, or background services. Always create a short-lived context via `await using var db = await contextFactory.CreateDbContextAsync(ct)`.
- **`src/DragonsDev.Bot`**:
  - Unified ASP.NET Core host (`Program.cs`) running DisCatSharp as an `IHostedService` (`Discord/`) alongside Minimal API endpoints (`Api/`).
  - Business logic must live in `DragonsDev.Core` services — never directly inside slash command handlers or HTTP endpoints.
- **`tests/DragonsDev.Tests`**:
  - xUnit unit and integration tests using In-Memory SQLite (`DataSource=:memory:`), `NSubstitute`, and `WebApplicationFactory<Program>`.

---

## 2. Discord Interactions & Visibility (`Ephemeral`)

- **Ephemeral by Default**:
  - All non-public bot responses (validation/permission errors, personal info/balance/stats, admin confirmations, settings updates, `/ping`, `/botstats`) **must** be sent with `ephemeral: true` (`AsEphemeral()`).
- **Public Interactions**:
  - Keep responses public only when other server members need to see or interact with the message (e.g., published bet pools, minigames, P2P transfer announcements).

---

## 3. Custom Application Emojis & DisCatSharp MCP

- Register and cache global Application Emojis via `IApplicationEmojiProvider` (`assets/dragon_scale.png` $\rightarrow$ `dragon_scale`), always with a Unicode fallback (`🐉`).
- **`dragon_scale` is strictly a currency symbol**: Only use it in economy/currency contexts (balances, transfers, gambling, shop/rewards) — never in generic commands such as `/ping` or `/botstats`.
- **Always verify DisCatSharp APIs** using the installed `DisCatSharp` MCP server (`search`, `find_symbol`, `fetch`, `get_source`) rather than guessing DSharpPlus-era signatures.

---

## 4. Code Style, Quality & Verification

- **Compiler & Formatting**:
  - `.NET 10` (`net10.0`), `Nullable=enable`, `TreatWarningsAsErrors=true`, file-scoped namespaces, max line length 120 (`.editorconfig`).
- **Verification Commands** (run before committing/pushing):
  - `dotnet build DragonsDev.slnx --configuration Release`
  - `dotnet test DragonsDev.slnx --configuration Release`
  - `dotnet format DragonsDev.slnx --verify-no-changes`
- **Git & Commits**:
  - Follow **Conventional Commits** (`feat(<scope>): ...`, `fix(<scope>): ...`, `refactor(<scope>): ...`, `test(<scope>): ...`, `chore(<scope>): ...`).
  - Never open or merge Pull Requests unless explicitly requested by the user.
