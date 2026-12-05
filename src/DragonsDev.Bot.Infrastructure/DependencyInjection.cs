using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Core.Services;
using DragonsDev.Bot.Infrastructure.Data;
using DragonsDev.Bot.Infrastructure.Options;
using DragonsDev.Bot.Infrastructure.Repositories;
using Microsoft.Data.Sqlite;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;

namespace DragonsDev.Bot.Infrastructure;

public static class DependencyInjection
{
    public static IServiceCollection AddInfrastructure(
        this IServiceCollection services,
        IConfiguration configuration)
    {
        DatabaseOptions dbOptions = configuration
            .GetSection(DatabaseOptions.SectionName)
            .Get<DatabaseOptions>() ?? new DatabaseOptions();

        services.Configure<DatabaseOptions>(configuration.GetSection(DatabaseOptions.SectionName));

        services.AddDbContextFactory<AppDbContext>(options =>
        {
            if (dbOptions.Provider.Equals("PostgreSQL", StringComparison.OrdinalIgnoreCase)
                || dbOptions.Provider.Equals("Postgres", StringComparison.OrdinalIgnoreCase))
            {
                options.UseNpgsql(dbOptions.ConnectionString);
            }
            else if (dbOptions.Provider.Equals("Sqlite", StringComparison.OrdinalIgnoreCase))
            {
                EnsureSqliteDirectoryExists(dbOptions.ConnectionString);
                options.UseSqlite(dbOptions.ConnectionString);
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

        services.AddSingleton<SettingsService>();
        services.AddSingleton<FeatureFlagService>();

        return services;
    }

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
