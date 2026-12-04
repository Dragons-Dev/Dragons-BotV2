using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using DragonsDev.Core.Abstractions;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using NSubstitute;
using Xunit;

namespace DragonsDev.Tests.Host;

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
            if (disposing && File.Exists(_tempDbPath))
            {
                try
                {
                    File.Delete(_tempDbPath);
                }
                catch (IOException)
                {
                    // Ignore transient file lock on cleanup
                }
            }
        }
    }
}
