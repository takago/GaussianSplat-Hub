// .NET 10 console example: standard HttpClient, no Hub SDK or XR dependency.
using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text.Json;

var origin = new Uri(Environment.GetEnvironmentVariable("GS_HUB_URL") ?? "http://127.0.0.1:27750");
var key = Environment.GetEnvironmentVariable("GS_API_KEY") ?? throw new Exception("Set GS_API_KEY privately");
if (origin.Scheme is not ("http" or "https") || origin.UserInfo != "" || origin.AbsolutePath != "/" || origin.Query != "" || origin.Fragment != "" || key.Length == 0) throw new Exception("Expected HTTP(S) origin and key");
using var http = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseProxy = false }) { BaseAddress = origin, Timeout = TimeSpan.FromSeconds(120) };
http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", key);
http.DefaultRequestHeaders.AcceptEncoding.ParseAdd("identity");
static string Id(string s) => Guid.Parse(s).ToString();
static string Kind(string s) => s is "scenes" or "objects" ? s : throw new ArgumentException("Choose scenes/objects");
static string Asset(string k, string u) => $"/v1/{Kind(k)}/{Id(u)}";
async Task<JsonElement> Json(string path, HttpContent? body = null) {
    using var r = body is null ? await http.GetAsync(path) : await http.PostAsync(path, body);
    r.EnsureSuccessStatusCode(); using var doc = JsonDocument.Parse(await r.Content.ReadAsStringAsync()); return doc.RootElement.Clone();
}
try {
    JsonElement result;
    switch (args[0]) {
        case "info": case "services": case "generators": result = await Json("/v1/" + args[0]); break;
        case "list": result = await Json($"/v1/{Kind(args[1])}?limit=20&q={Uri.EscapeDataString(args.Length > 2 ? args[2] : "")}"); break;
        case "get": result = await Json(Asset(args[1], args[2])); break;
        case "refresh": using (var body = new StringContent("{}", System.Text.Encoding.UTF8, "application/json")) result = await Json($"/v1/services/{Id(args[1])}/test", body); break;
        case "job": result = await Json("/v1/jobs/" + Id(args[1])); break;
        case "text":
            if (args[4] is not ("prompt" or "text")) throw new ArgumentException("Choose prompt/text");
            using (var body = new FormUrlEncodedContent(new Dictionary<string,string> {{"service_id",Id(args[1])},{"model",args[2]},{"name",args[3]},{args[4],args[5]}})) result = await Json("/v1/jobs",body);
            break;
        case "image":
            using (var file = File.OpenRead(args[4])) using (var form = new MultipartFormDataContent()) {
                if (file.Length is <=0 or > 32*1024*1024) throw new ArgumentException("Invalid image size");
                form.Add(new StringContent(Id(args[1])),"service_id"); form.Add(new StringContent(args[2]),"model"); form.Add(new StringContent(args[3]),"name"); form.Add(new StreamContent(file),"image","input.image"); result=await Json("/v1/jobs",form);
            } break;
        case "download": {
            var path=Asset(args[1],args[2]);var m=(await Json(path)).GetProperty("manifest");
            if(m.GetProperty("id").GetString()!=Id(args[2]) || m.GetProperty("kind").GetString()!=Kind(args[1])[..^1]) throw new Exception("Manifest identity mismatch");
            var d=m.GetProperty("files").GetProperty("content");long size=d.GetProperty("bytes").GetInt64();var expected=d.GetProperty("sha256").GetString();
            if(size is <=0 or > 256*1024*1024 || expected is null || !System.Text.RegularExpressions.Regex.IsMatch(expected,"^[0-9a-f]{64}$")) throw new Exception("Invalid descriptor");
            var dest=args[3];var tmp=dest+".part-"+Guid.NewGuid();
            using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(120));
            try {
                using var r=await http.GetAsync(path+"/content",HttpCompletionOption.ResponseHeadersRead,timeout.Token);r.EnsureSuccessStatusCode();
                if(r.Content.Headers.ContentLength!=size || r.Content.Headers.ContentEncoding.Any(e=>e!="identity"))throw new Exception("Invalid asset headers");
                using var stream=await r.Content.ReadAsStreamAsync(timeout.Token);using var hash=IncrementalHash.CreateHash(HashAlgorithmName.SHA256);long count=0;
                using(var file=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write)){var buffer=new byte[1024*1024];int n;while((n=await stream.ReadAsync(buffer,timeout.Token))>0){count+=n;if(count>size)throw new Exception("Oversize asset");hash.AppendData(buffer,0,n);await file.WriteAsync(buffer.AsMemory(0,n),timeout.Token);}}
                if(count!=size || !string.Equals(Convert.ToHexString(hash.GetHashAndReset()),expected,StringComparison.OrdinalIgnoreCase))throw new Exception("Asset hash/size mismatch");
                File.Move(tmp,dest,overwrite:false); Console.WriteLine("Verified SHA-256 and length (not JWS): "+dest); return 0;
            }finally{File.Delete(tmp);}
        }
        default: throw new ArgumentException("See examples/README.md");
    }
    Console.WriteLine(JsonSerializer.Serialize(result,new JsonSerializerOptions{WriteIndented=true}));return 0;
} catch(Exception e){Console.Error.WriteLine($"Example failed: {e.GetType().Name}; inspect job list before retrying a submission.");return 1;}
