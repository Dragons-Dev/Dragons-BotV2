using System.Data.Common;
using Microsoft.Data.Sqlite;
using Microsoft.EntityFrameworkCore.Diagnostics;

namespace DragonsDev.Bot.Infrastructure.Data;

public sealed class SqlitePragmaInterceptor : DbConnectionInterceptor
{
    public override void ConnectionOpened(DbConnection connection, ConnectionEndEventData eventData)
    {
        if (connection is SqliteConnection sqliteConnection)
        {
            ApplyPragmas(sqliteConnection);
        }
    }

    public override async Task ConnectionOpenedAsync(
        DbConnection connection,
        ConnectionEndEventData eventData,
        CancellationToken cancellationToken = default)
    {
        if (connection is SqliteConnection sqliteConnection)
        {
            await ApplyPragmasAsync(sqliteConnection, cancellationToken);
        }
    }

    private static void ApplyPragmas(SqliteConnection connection)
    {
        using SqliteCommand cmd = connection.CreateCommand();
        cmd.CommandText = BuildPragmaSql(connection.DataSource);
        cmd.ExecuteNonQuery();
    }

    private static async Task ApplyPragmasAsync(SqliteConnection connection, CancellationToken cancellationToken)
    {
        await using SqliteCommand cmd = connection.CreateCommand();
        cmd.CommandText = BuildPragmaSql(connection.DataSource);
        await cmd.ExecuteNonQueryAsync(cancellationToken);
    }

    private static string BuildPragmaSql(string? dataSource)
    {
        bool isInMemory = string.IsNullOrWhiteSpace(dataSource)
            || dataSource.Equals(":memory:", StringComparison.OrdinalIgnoreCase);

        return isInMemory
            ? "PRAGMA foreign_keys = ON; PRAGMA busy_timeout = 5000;"
            : "PRAGMA journal_mode = WAL; PRAGMA foreign_keys = ON; PRAGMA busy_timeout = 5000;";
    }
}
