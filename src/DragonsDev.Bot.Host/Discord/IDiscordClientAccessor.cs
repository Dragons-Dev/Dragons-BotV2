using DisCatSharp;

namespace DragonsDev.Bot.Host.Discord;

/// <summary>
/// Provides controlled read access to the active <see cref="DiscordClient"/> for background workers and API endpoints.
/// </summary>
public interface IDiscordClientAccessor
{
    DiscordClient? Client { get; }

    bool IsConnected { get; }
}
