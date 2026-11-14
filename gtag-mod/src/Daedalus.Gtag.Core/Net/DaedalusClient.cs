using System;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace Daedalus.Gtag.Net
{
    public sealed class DaedalusClient
    {
        readonly HttpClient _http;
        readonly string _base;
        readonly string _key;

        public DaedalusClient(HttpClient http, string baseUrl, string apiKey)
        {
            _http = http ?? throw new ArgumentNullException(nameof(http));
            _base = (baseUrl ?? "").TrimEnd('/');
            _key = (apiKey ?? "").Trim();
        }

        public async Task<HealthResult> HealthAsync(CancellationToken ct = default)
        {
            using var req = NewRequest(HttpMethod.Get, "/api/v1/gtag/health");
            using var resp = await _http.SendAsync(req, ct).ConfigureAwait(false);
            var body = await resp.Content.ReadAsStringAsync().ConfigureAwait(false);
            return JsonLite.ParseHealth(body, (int)resp.StatusCode);
        }

        public async Task<TurnResult> TurnAsync(byte[]? wav, string message, GameSnapshot game, int? conversationId, string? voice, CancellationToken ct = default)
        {
            var b64 = wav != null && wav.Length > 0 ? Convert.ToBase64String(wav) : "";
            var json = JsonLite.TurnBody(message ?? "", b64, "wav", conversationId, game, voice);
            using var req = NewRequest(HttpMethod.Post, "/api/v1/gtag/turn");
            req.Content = new StringContent(json, Encoding.UTF8, "application/json");
            using var resp = await _http.SendAsync(req, ct).ConfigureAwait(false);
            var body = await resp.Content.ReadAsStringAsync().ConfigureAwait(false);
            return JsonLite.ParseTurn(body, (int)resp.StatusCode);
        }

        HttpRequestMessage NewRequest(HttpMethod method, string path)
        {
            var req = new HttpRequestMessage(method, _base + path);
            req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", _key);
            req.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
            return req;
        }
    }
}
