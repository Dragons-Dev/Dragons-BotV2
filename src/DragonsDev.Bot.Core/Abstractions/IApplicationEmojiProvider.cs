namespace DragonsDev.Bot.Core.Abstractions;

public interface IApplicationEmojiProvider
{
    string GetEmojiOrFallback(string name, string fallback);
}
