using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using DragonsDev.Bot.Core.Abstractions;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Data.Sqlite;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using NSubstitute;
using Xunit;

namespace DragonsDev.Bot.Tests.Host;

public sealed class WebEndpointsTests : IClassFixture<WebEndpointsTests.TestWebApplicationFactory>
{
    private readonly HttpClient _client;

    public WebEndpointsTests(TestWebApplicationFactory factory)
    {
        _client = factory.CreateClient();
    }

    [Fact]
    public async Task HealthEndpoint_ReturnsOkWithHealthyDatabase()
    {
        HttpResponseMessage response = await _client.GetAsync("/health");
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);

        JsonElement payload = await response.Content.ReadFromJsonAsync<JsonElement>();
        Assert.Equal("healthy", payload.GetProperty("status").GetString());
        Assert.Equal("connected", payload.GetProperty("database").GetString());
        Assert.Equal("connected", payload.GetProperty("discord").GetString());
    }

    [Fact]
    public async Task StatsEndpoint_ReturnsBotSnapshotMetrics()
    {
        HttpResponseMessage response = await _client.GetAsync("/api/stats");
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);

        JsonElement payload = await response.Content.ReadFromJsonAsync<JsonElement>();
        Assert.True(payload.GetProperty("isConnected").GetBoolean());
        Assert.Equal("DragonsBotTest", payload.GetProperty("botUsername").GetString());
        Assert.Equal(5, payload.GetProperty("guildCount").GetInt32());
        Assert.Equal(42, payload.GetProperty("gatewayPingMs").GetInt32());
    }

    [Fact]
    public async Task GuildSettingsEndpoints_SupportCrudValidateKeysAndReturnStringSnowflakes()
    {
        const string guildId = "884435317057286214";

        HttpResponseMessage badKeyResponse = await _client.PutAsJsonAsync(
            $"/api/guilds/{guildId}/settings/NotARealKey",
            new { value = "abc" });
        Assert.Equal(HttpStatusCode.BadRequest, badKeyResponse.StatusCode);

        HttpResponseMessage badSnowflakeResponse = await _client.PutAsJsonAsync(
            $"/api/guilds/{guildId}/settings/ModLogChannel",
            new { value = "not-a-channel-id" });
        Assert.Equal(HttpStatusCode.BadRequest, badSnowflakeResponse.StatusCode);

        HttpResponseMessage putResponse = await _client.PutAsJsonAsync(
            $"/api/guilds/{guildId}/settings/CurrencyName",
            new { value = "Dragon Scales" });
        Assert.Equal(HttpStatusCode.OK, putResponse.StatusCode);

        JsonElement listPayload = await _client.GetFromJsonAsync<JsonElement>($"/api/guilds/{guildId}/settings");
        Assert.Equal(1, listPayload.GetArrayLength());
        Assert.Equal(JsonValueKind.String, listPayload[0].GetProperty("guildId").ValueKind);
        Assert.Equal(guildId, listPayload[0].GetProperty("guildId").GetString());
        Assert.Equal("CurrencyName", listPayload[0].GetProperty("key").GetString());
        Assert.Equal("Dragon Scales", listPayload[0].GetProperty("value").GetString());

        HttpResponseMessage deleteResponse = await _client.DeleteAsync(
            $"/api/guilds/{guildId}/settings/CurrencyName");
        Assert.Equal(HttpStatusCode.NoContent, deleteResponse.StatusCode);

        HttpResponseMessage deleteAgainResponse = await _client.DeleteAsync(
            $"/api/guilds/{guildId}/settings/CurrencyName");
        Assert.Equal(HttpStatusCode.NotFound, deleteAgainResponse.StatusCode);
    }

    [Fact]
    public async Task GuildFeatureFlagEndpoints_SupportOverrideAndReset()
    {
        const string guildId = "888111222333444555";

        JsonElement initial = await _client.GetFromJsonAsync<JsonElement>(
            $"/api/guilds/{guildId}/features/economy");
        Assert.True(initial.GetProperty("isEnabled").GetBoolean());
        Assert.Equal(guildId, initial.GetProperty("guildId").GetString());

        HttpResponseMessage putResponse = await _client.PutAsJsonAsync(
            $"/api/guilds/{guildId}/features/economy",
            new { isEnabled = false });
        Assert.Equal(HttpStatusCode.OK, putResponse.StatusCode);

        JsonElement overridden = await _client.GetFromJsonAsync<JsonElement>(
            $"/api/guilds/{guildId}/features/economy");
        Assert.False(overridden.GetProperty("isEnabled").GetBoolean());

        HttpResponseMessage deleteResponse = await _client.DeleteAsync(
            $"/api/guilds/{guildId}/features/economy");
        Assert.Equal(HttpStatusCode.NoContent, deleteResponse.StatusCode);

        JsonElement afterReset = await _client.GetFromJsonAsync<JsonElement>(
            $"/api/guilds/{guildId}/features/economy");
        Assert.True(afterReset.GetProperty("isEnabled").GetBoolean());
    }

    [Fact]
    public async Task Join2CreateEndpoint_ReturnsTempChannelsAndRespectsFeatureFlag()
    {
        const string guildId = "999111222333444555";

        HttpResponseMessage enabledResponse = await _client.GetAsync($"/api/guilds/{guildId}/voice/temp-channels");
        Assert.Equal(HttpStatusCode.OK, enabledResponse.StatusCode);

        HttpResponseMessage disableResponse = await _client.PutAsJsonAsync(
            $"/api/guilds/{guildId}/features/join2create",
            new { isEnabled = false });
        Assert.Equal(HttpStatusCode.OK, disableResponse.StatusCode);

        HttpResponseMessage blockedResponse = await _client.GetAsync($"/api/guilds/{guildId}/voice/temp-channels");
        Assert.Equal(HttpStatusCode.Forbidden, blockedResponse.StatusCode);

        await _client.DeleteAsync($"/api/guilds/{guildId}/features/join2create");
    }

    public sealed class TestWebApplicationFactory : WebApplicationFactory<Program>
    {
        private readonly string _tempDbPath = Path.Combine(
            Path.GetTempPath(),
            $"dragonsdev_test_{Guid.NewGuid():N}.db");

        protected override void ConfigureWebHost(IWebHostBuilder builder)
        {
            builder.ConfigureAppConfiguration((_, config) =>
            {
                config.AddInMemoryCollection(new Dictionary<string, string?>
                {
                    ["Database:Provider"] = "Sqlite",
                    ["Database:ConnectionString"] = $"Data Source={_tempDbPath}",
                    ["Database:AutoEnsureCreated"] = "true",
                    ["Discord:Token"] = string.Empty,
                });
            });

            builder.ConfigureServices(services =>
            {
                IBotStatusProvider mockStatus = Substitute.For<IBotStatusProvider>();
                mockStatus.GetSnapshot().Returns(new BotStatusSnapshot(
                    IsConnected: true,
                    BotUsername: "DragonsBotTest",
                    GuildCount: 5,
                    GatewayPingMs: 42,
                    StartedAt: DateTimeOffset.UtcNow.AddMinutes(-10),
                    Uptime: TimeSpan.FromMinutes(10),
                    Version: "4.0.0"));

                services.RemoveAll<IBotStatusProvider>();
                services.AddSingleton(mockStatus);
            });
        }

        protected override void Dispose(bool disposing)
        {
            base.Dispose(disposing);
            if (!disposing)
            {
                return;
            }

            SqliteConnection.ClearAllPools();
            foreach (string suffix in new[] { string.Empty, "-wal", "-shm" })
            {
                string path = _tempDbPath + suffix;
                if (File.Exists(path))
                {
                    try
                    {
                        File.Delete(path);
                    }
                    catch (IOException)
                    {
                        // Ignore transient file lock on cleanup
                    }
                }
            }
        }
    }
}
