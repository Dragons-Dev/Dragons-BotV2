using System.Collections.Concurrent;
using DisCatSharp;
using DisCatSharp.Entities;
using DragonsDev.Bot.Core.Abstractions;

namespace DragonsDev.Bot.Host.Discord;

public sealed class ApplicationEmojiCache(ILogger<ApplicationEmojiCache> logger) : IApplicationEmojiProvider, IDisposable
{
    private readonly ConcurrentDictionary<string, string> _emojis = new(StringComparer.OrdinalIgnoreCase);
    private readonly SemaphoreSlim _syncLock = new(1, 1);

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

        await _syncLock.WaitAsync(cancellationToken);
        try
        {
            if (_emojis.ContainsKey(name))
            {
                return;
            }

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
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            logger.LogDebug("Application emoji sync for '{EmojiName}' was cancelled.", name);
        }
        catch (Exception ex)
        {
            logger.LogWarning(ex, "Failed to ensure application emoji '{EmojiName}'.", name);
        }
        finally
        {
            _syncLock.Release();
        }
    }

    public void Dispose() => _syncLock.Dispose();
}
