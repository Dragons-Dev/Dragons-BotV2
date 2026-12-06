using System.Text.Json;
using System.Text.Json.Serialization;
using DragonsDev.Bot.Host.Options;
using Microsoft.Extensions.Options;

namespace DragonsDev.Bot.Host.Discord.Join2Create;

public sealed record VoiceChannelSuffix(string Suffix, bool AppendPossessiveS, IReadOnlyList<string> Statuses);

public sealed class VoiceChannelSuffixProvider
{
    private static readonly VoiceChannelSuffix Fallback = new(" Channel", true, []);

    private readonly IReadOnlyList<VoiceChannelSuffix> _suffixes;

    public VoiceChannelSuffixProvider(
        IOptions<DiscordOptions> options,
        ILogger<VoiceChannelSuffixProvider> logger)
    {
        string path = Path.Combine(AppContext.BaseDirectory, options.Value.EmojiAssetsPath, "suffix.json");
        _suffixes = LoadSuffixes(path, logger);
    }

    public VoiceChannelSuffix PickRandom()
    {
        if (_suffixes.Count == 0)
        {
            return Fallback;
        }

        return _suffixes[Random.Shared.Next(_suffixes.Count)];
    }

    public static string? PickRandomStatus(VoiceChannelSuffix suffix)
    {
        if (suffix.Statuses.Count == 0)
        {
            return null;
        }

        return suffix.Statuses[Random.Shared.Next(suffix.Statuses.Count)];
    }

    private static IReadOnlyList<VoiceChannelSuffix> LoadSuffixes(string path, ILogger logger)
    {
        if (!File.Exists(path))
        {
            logger.LogWarning("Join2Create suffix file not found at '{Path}'. Using default fallback.", path);
            return [Fallback];
        }

        try
        {
            string json = File.ReadAllText(path);
            Dictionary<string, SuffixJsonEntry>? raw = JsonSerializer.Deserialize<Dictionary<string, SuffixJsonEntry>>(json);
            if (raw is null || raw.Count == 0)
            {
                return [Fallback];
            }

            return raw.Select(kvp => new VoiceChannelSuffix(
                    kvp.Key,
                    kvp.Value.SFlag,
                    kvp.Value.Status ?? []))
                .ToList();
        }
        catch (Exception ex)
        {
            logger.LogWarning(ex, "Failed to parse Join2Create suffix file at '{Path}'. Using default fallback.", path);
            return [Fallback];
        }
    }

    private sealed class SuffixJsonEntry
    {
        [JsonPropertyName("s_flag")]
        public bool SFlag { get; set; }

        [JsonPropertyName("status")]
        public List<string>? Status { get; set; }
    }
}
