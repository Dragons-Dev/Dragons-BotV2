using DragonsDev.Bot.Core.Entities;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata;
using Microsoft.EntityFrameworkCore.Storage.ValueConversion;

namespace DragonsDev.Bot.Infrastructure.Data;

public sealed class AppDbContext(DbContextOptions<AppDbContext> options) : DbContext(options)
{
    public DbSet<GuildSetting> GuildSettings => Set<GuildSetting>();

    public DbSet<FeatureFlag> FeatureFlags => Set<FeatureFlag>();

    public DbSet<TempVoiceChannel> TempVoiceChannels => Set<TempVoiceChannel>();

    protected override void ConfigureConventions(ModelConfigurationBuilder configurationBuilder)
    {
        base.ConfigureConventions(configurationBuilder);

        configurationBuilder.Properties<ulong>()
            .HaveConversion<SnowflakeToLongConverter>();

        configurationBuilder.Properties<ulong?>()
            .HaveConversion<NullableSnowflakeToLongConverter>();
    }

    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        base.OnModelCreating(modelBuilder);

        modelBuilder.Entity<GuildSetting>(entity =>
        {
            entity.ToTable("guild_settings");
            entity.HasKey(e => e.Id);

            entity.Property(e => e.GuildId)
                .IsRequired();

            entity.Property(e => e.Key)
                .HasConversion<int>()
                .IsRequired();

            entity.Property(e => e.Value)
                .HasMaxLength(1024)
                .IsRequired();

            entity.Property(e => e.UpdatedAt)
                .IsRequired();

            entity.HasIndex(e => new { e.GuildId, e.Key })
                .IsUnique();
        });

        modelBuilder.Entity<FeatureFlag>(entity =>
        {
            entity.ToTable("feature_flags");
            entity.HasKey(e => e.Id);

            entity.Property(e => e.FeatureKey)
                .HasMaxLength(128)
                .IsRequired();

            entity.Property(e => e.IsEnabled)
                .IsRequired();

            entity.Property(e => e.UpdatedAt)
                .IsRequired();

            entity.HasIndex(e => new { e.FeatureKey, e.GuildId })
                .IsUnique();

            // Enforces uniqueness for global flags (GuildId IS NULL) across both SQLite and PostgreSQL.
            entity.HasIndex(e => e.FeatureKey)
                .IsUnique()
                .HasFilter("\"GuildId\" IS NULL");
        });

        modelBuilder.Entity<TempVoiceChannel>(entity =>
        {
            entity.ToTable("temp_voice_channels");
            entity.HasKey(e => e.ChannelId);

            entity.Property(e => e.GuildId)
                .IsRequired();

            entity.Property(e => e.OwnerId)
                .IsRequired();

            entity.Property(e => e.DerivedChannelId)
                .IsRequired();

            entity.Property(e => e.CreatedAt)
                .IsRequired();

            entity.HasIndex(e => e.GuildId);
        });

        // SQLite does not support ORDER BY or comparisons on TEXT DateTimeOffset values;
        // store DateTimeOffset as sortable binary ticks on SQLite only.
        if (Database.ProviderName?.Contains("Sqlite", StringComparison.OrdinalIgnoreCase) == true)
        {
            DateTimeOffsetToBinaryConverter converter = new();
            foreach (IMutableEntityType entityType in modelBuilder.Model.GetEntityTypes())
            {
                foreach (IMutableProperty property in entityType.GetProperties())
                {
                    if (property.ClrType == typeof(DateTimeOffset) || property.ClrType == typeof(DateTimeOffset?))
                    {
                        property.SetValueConverter(converter);
                    }
                }
            }
        }
    }

    private sealed class SnowflakeToLongConverter()
        : ValueConverter<ulong, long>(v => unchecked((long)v), v => unchecked((ulong)v));

    private sealed class NullableSnowflakeToLongConverter()
        : ValueConverter<ulong?, long?>(
            v => v.HasValue ? unchecked((long)v.Value) : null,
            v => v.HasValue ? unchecked((ulong)v.Value) : null);
}
