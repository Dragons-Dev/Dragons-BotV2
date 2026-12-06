using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Core.Services;
using DragonsDev.Bot.Infrastructure.Data;
using DragonsDev.Bot.Infrastructure.Options;
using DragonsDev.Bot.Infrastructure.Repositories;
using Microsoft.Data.Sqlite;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Options;

namespace DragonsDev.Bot.Infrastructure;

public static class DependencyInjection
{
    public static IServiceCollection AddInfrastructure(
        this IServiceCollection services,
        IConfiguration configuration)
    {
        services.AddOptions<DatabaseOptions>()
            .Bind(configuration.GetSection(DatabaseOptions.SectionName))
            .Validate(
                o => !string.IsNullOrWhiteSpace(o.ConnectionString),
                "Database:ConnectionString must be configured.")
            .Validate(
                o => IsSupportedProvider(o.Provider),
                "Database:Provider must be 'PostgreSQL' or 'Sqlite'.")
            .ValidateOnStart();

        services.AddSingleton<SqlitePragmaInterceptor>();

        services.AddDbContextFactory<AppDbContext>((sp, options) =>
        {
            DatabaseOptions dbOptions = sp.GetRequiredService<IOptions<DatabaseOptions>>().Value;
            if (IsPostgres(dbOptions.Provider))
            {
                options.UseNpgsql(dbOptions.ConnectionString);
            }
            else if (IsSqlite(dbOptions.Provider))
            {
                EnsureSqliteDirectoryExists(dbOptions.ConnectionString);
                options.UseSqlite(dbOptions.ConnectionString)
                    .AddInterceptors(sp.GetRequiredService<SqlitePragmaInterceptor>());
            }
            else
            {
                throw new InvalidOperationException(
                    $"Unsupported database provider '{dbOptions.Provider}'. Expected 'PostgreSQL' or 'Sqlite'.");
            }
        });

        services.AddMemoryCache();

        services.AddSingleton<ISettingsRepository, EfSettingsRepository>();
        services.AddSingleton<IFeatureFlagRepository, EfFeatureFlagRepository>();
        services.AddSingleton<ITempVoiceChannelRepository, EfTempVoiceChannelRepository>();

        services.AddSingleton<SettingsService>();
        services.AddSingleton<FeatureFlagService>();
        services.AddSingleton<Join2CreateService>();

        return services;
    }

    private static bool IsSupportedProvider(string? provider)
        => IsPostgres(provider) || IsSqlite(provider);

    private static bool IsPostgres(string? provider)
        => provider is not null && (
            provider.Equals("PostgreSQL", StringComparison.OrdinalIgnoreCase)
            || provider.Equals("Postgres", StringComparison.OrdinalIgnoreCase));

    private static bool IsSqlite(string? provider)
        => provider is not null && provider.Equals("Sqlite", StringComparison.OrdinalIgnoreCase);

    private static void EnsureSqliteDirectoryExists(string connectionString)
    {
        SqliteConnectionStringBuilder builder = new(connectionString);
        if (string.IsNullOrWhiteSpace(builder.DataSource)
            || builder.DataSource.Equals(":memory:", StringComparison.OrdinalIgnoreCase))
        {
            return;
        }

        string? directory = Path.GetDirectoryName(Path.GetFullPath(builder.DataSource));
        if (!string.IsNullOrEmpty(directory))
        {
            Directory.CreateDirectory(directory);
        }
    }
}
