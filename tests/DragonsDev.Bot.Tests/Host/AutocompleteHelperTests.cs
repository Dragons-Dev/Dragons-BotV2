using DisCatSharp.Entities;
using DragonsDev.Bot.Core.Enums;
using DragonsDev.Bot.Core.Metadata;
using DragonsDev.Bot.Host.Discord.Autocomplete;
using DragonsDev.Bot.Host.Discord.UI;
using Xunit;

namespace DragonsDev.Bot.Tests.Host;

public sealed class AutocompleteHelperTests
{
    [Fact]
    public void Filter_PrioritizesPrefixMatchesAndCapsAtDiscordLimit()
    {
        List<AutocompleteItem> items = Enumerable.Range(1, 40)
            .Select(i => new AutocompleteItem($"Item {i:D2}", $"val_{i:D2}"))
            .ToList();

        items.Add(new AutocompleteItem("Currency Name", "CurrencyName"));
        items.Add(new AutocompleteItem("Server Currency Config", "ServerCurrency"));

        IReadOnlyList<DiscordApplicationCommandAutocompleteChoice> allChoices = AutocompleteHelper.Filter(items, null);
        Assert.Equal(AutocompleteHelper.MaxChoices, allChoices.Count);

        IReadOnlyList<DiscordApplicationCommandAutocompleteChoice> filtered = AutocompleteHelper.Filter(items, "curr");
        Assert.Equal(2, filtered.Count);
        Assert.Equal("Currency Name", filtered[0].Name);
        Assert.Equal("Server Currency Config", filtered[1].Name);
    }

    [Fact]
    public void SettingMetadata_TryParseMatchesEnumNameAndDisplayName()
    {
        Assert.True(SettingMetadata.TryParse("ModLogChannel", out SettingKey byEnum));
        Assert.Equal(SettingKey.ModLogChannel, byEnum);

        Assert.True(SettingMetadata.TryParse("mod log channel", out SettingKey byDisplay));
        Assert.Equal(SettingKey.ModLogChannel, byDisplay);

        Assert.Equal("<@&123>", DiscordSettingFormatter.FormatValue(SettingKey.TeamRole, "123"));
        Assert.Equal("<#456>", DiscordSettingFormatter.FormatValue(SettingKey.ModLogChannel, "456"));
        Assert.Equal("`Scales`", DiscordSettingFormatter.FormatValue(SettingKey.CurrencyName, "Scales"));

        Assert.False(SettingMetadata.TryParse("unknown_key", out _));
    }
}
