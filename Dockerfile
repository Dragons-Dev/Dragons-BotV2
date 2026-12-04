# syntax=docker/dockerfile:1

FROM mcr.microsoft.com/dotnet/sdk:10.0-alpine AS build
WORKDIR /src

COPY Directory.Build.props DragonsDev.slnx ./
COPY src/DragonsDev.Core/DragonsDev.Core.csproj src/DragonsDev.Core/
COPY src/DragonsDev.Infrastructure/DragonsDev.Infrastructure.csproj src/DragonsDev.Infrastructure/
COPY src/DragonsDev.Bot/DragonsDev.Bot.csproj src/DragonsDev.Bot/
RUN dotnet restore src/DragonsDev.Bot/DragonsDev.Bot.csproj

COPY assets/ assets/
COPY src/ src/
RUN dotnet publish src/DragonsDev.Bot/DragonsDev.Bot.csproj \
    --configuration Release \
    --no-restore \
    --output /app/publish

FROM mcr.microsoft.com/dotnet/aspnet:10.0-alpine AS runtime
WORKDIR /app

ENV ASPNETCORE_URLS=http://+:8080
EXPOSE 8080

COPY --from=build /app/publish ./

USER $APP_UID
ENTRYPOINT ["dotnet", "DragonsDev.Bot.dll"]
