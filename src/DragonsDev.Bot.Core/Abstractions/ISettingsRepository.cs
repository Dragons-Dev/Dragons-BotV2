using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Enums;

namespace DragonsDev.Bot.Core.Abstractions;

public interface ISettingsRepository
{
    Task<GuildSetting?> GetAsync(ulong guildId, SettingKey key, CancellationToken cancellationToken = default);

    Task<IReadOnlyList<GuildSetting>> GetByGuildAsync(ulong guildId, CancellationToken cancellationToken = default);

    Task<IReadOnlyList<GuildSetting>> GetByKeyAsync(SettingKey key, CancellationToken cancellationToken = default);

    Task<GuildSetting> UpsertAsync(
        ulong guildId,
        SettingKey key,
        string value,
        CancellationToken cancellationToken = default);

    Task<bool> DeleteAsync(ulong guildId, SettingKey key, CancellationToken cancellationToken = default);
}
