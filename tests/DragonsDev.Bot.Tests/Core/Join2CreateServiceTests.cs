using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Exceptions;
using DragonsDev.Bot.Core.Services;
using DragonsDev.Bot.Infrastructure.Repositories;
using DragonsDev.Bot.Tests.Infrastructure;
using Xunit;

namespace DragonsDev.Bot.Tests.Core;

public sealed class Join2CreateServiceTests
{
    [Fact]
    public async Task LifecycleCrud_WorksAgainstSqliteInMemory()
    {
        await using SqliteTestContextFactory factory = await SqliteTestContextFactory.CreateAsync();
        EfTempVoiceChannelRepository repository = new(factory);
        Join2CreateService service = new(repository);

        const ulong guildId = 100UL;
        const ulong channelId = 200UL;
        const ulong ownerId = 300UL;
        const ulong newOwnerId = 400UL;
        const ulong triggerId = 500UL;

        TempVoiceChannel created = await service.RegisterAsync(guildId, channelId, ownerId, triggerId);
        Assert.Equal(channelId, created.ChannelId);
        Assert.Equal(ownerId, created.OwnerId);

        IReadOnlyList<TempVoiceChannel> guildChannels = await service.GetByGuildAsync(guildId);
        Assert.Single(guildChannels);

        Assert.True(await service.TransferOwnershipAsync(channelId, newOwnerId));
        TempVoiceChannel? updated = await service.GetAsync(channelId);
        Assert.NotNull(updated);
        Assert.Equal(newOwnerId, updated.OwnerId);

        Assert.True(await service.RemoveAsync(channelId));
        Assert.Null(await service.GetAsync(channelId));
    }

    [Fact]
    public void BuildChannelName_AppliesGermanPossessiveSRuleAndTruncates()
    {
        Assert.Equal("Pauls Gummizelle", Join2CreateService.BuildChannelName("Paul", " Gummizelle", true));
        Assert.Equal("Lucas Gummizelle", Join2CreateService.BuildChannelName("Lucas", " Gummizelle", true));
        Assert.Equal("Paul.exe", Join2CreateService.BuildChannelName("Paul", ".exe", false));

        string longName = new('A', 120);
        string built = Join2CreateService.BuildChannelName(longName, " Suffix", true);
        Assert.Equal(Join2CreateService.MaxChannelNameLength, built.Length);
    }

    [Fact]
    public void ValidationHelpers_RejectOutOfRangeLimitAndBitrate()
    {
        Assert.Equal(0, Join2CreateService.ValidateUserLimit(0));
        Assert.Equal(99, Join2CreateService.ValidateUserLimit(99));
        Assert.Throws<DomainValidationException>(() => Join2CreateService.ValidateUserLimit(-1));
        Assert.Throws<DomainValidationException>(() => Join2CreateService.ValidateUserLimit(100));

        Assert.Equal(64, Join2CreateService.ValidateBitrateKbps(64, 96));
        Assert.Throws<DomainValidationException>(() => Join2CreateService.ValidateBitrateKbps(7, 96));
        Assert.Throws<DomainValidationException>(() => Join2CreateService.ValidateBitrateKbps(128, 96));
    }
}
