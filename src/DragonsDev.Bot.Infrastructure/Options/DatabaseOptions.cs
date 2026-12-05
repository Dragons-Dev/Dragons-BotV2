namespace DragonsDev.Bot.Infrastructure.Options;

public sealed class DatabaseOptions
{
    public const string SectionName = "Database";

    /// <summary>
    /// Supported values: "Sqlite" (default for local dev) or "PostgreSQL" (recommended for production).
    /// </summary>
    public string Provider { get; set; } = "Sqlite";

    public string ConnectionString { get; set; } = "Data Source=data/dragonsbot.db";

    public bool AutoEnsureCreated { get; set; } = true;
}
