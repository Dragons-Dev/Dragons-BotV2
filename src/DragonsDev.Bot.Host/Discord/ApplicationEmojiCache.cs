using System.Collections.Concurrent;
using DisCatSharp;
using DisCatSharp.Entities;
using DragonsDev.Bot.Core.Abstractions;

namespace DragonsDev.Bot.Host.Discord;

public sealed class ApplicationEmojiCache(ILogger<ApplicationEmojiCache> logger) : IApplicationEmojiProvider
{
    private readonly ConcurrentDictionary<string, string> _emojis = new(StringComparer.OrdinalIgnoreCase);

    public string GetEmojiOrFallback(string name, string fallback)
        => _emojis.TryGetValue(name, out string? emoji) && !string.IsNullOrEmpty(emoji) ? emoji : fallback;

    public async Task EnsureEmojiAsync(
        DiscordClient client,
        string name,
        string filePath,
        CancellationToken cancellationToken = default)
    {
        if (_emojis.ContainsKey(name))
        {
            return;
        }

        try
        {
            IReadOnlyList<DiscordApplicationEmoji> existing = await client.GetApplicationEmojisAsync();

            foreach (DiscordApplicationEmoji emoji in existing)
            {
                _emojis[emoji.Name] = emoji.ToString();
            }

            if (_emojis.ContainsKey(name))
            {
                logger.LogDebug("Found existing application emoji '{EmojiName}': {Emoji}", name, _emojis[name]);
                return;
            }

            if (!File.Exists(filePath))
            {
                logger.LogWarning("Application emoji asset not found at '{FilePath}'.", filePath);
                return;
            }

            await using FileStream stream = File.OpenRead(filePath);
            DiscordApplicationEmoji created = await client.CreateApplicationEmojiAsync(name, stream);

            _emojis[name] = created.ToString();
            logger.LogInformation("Created application emoji '{EmojiName}': {Emoji}", name, _emojis[name]);
        }
        catch (Exception ex)
        {
            logger.LogWarning(ex, "Failed to ensure application emoji '{EmojiName}'.", name);
        }
    }
}
