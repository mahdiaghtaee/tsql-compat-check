using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using Microsoft.SqlServer.TransactSql.ScriptDom;
using TsqlCompatCheck;

const string usage = """
Usage: tsql-compat-check --server <2016|2017|2019|2022> --compat <level> [--format text|json] <sql-file-or-directory>

Recursively scan .sql scripts without connecting to a database.
Set the engine and database compatibility level separately.
Exit: 0 no findings; 1 compatibility findings; 2 invalid input or incomplete analysis.
""";
if (args is ["--help"] or ["-h"])
{
    Console.WriteLine(usage);
    return 0;
}
var (server, compat, format, path) = (0, 0, "text", (string?)null);
var endOptions = false;
var seen = new HashSet<string>(StringComparer.Ordinal);
for (var i = 0; i < args.Length; i++)
{
    var arg = args[i];
    if (!endOptions && arg == "--")
        endOptions = true;
    else if (!endOptions && arg.StartsWith('-'))
    {
        if (arg is not ("--server" or "--compat" or "--format") || !seen.Add(arg) || i + 1 == args.Length)
            return Fail($"Unexpected or incomplete option: {arg}.");
        var value = args[++i];
        switch (arg)
        {
            case "--server" when int.TryParse(value, out server): break;
            case "--compat" when int.TryParse(value, out compat): break;
            case "--format" when value is "text" or "json": format = value; break;
            default: return Fail($"Invalid value for {arg}.");
        }
    }
    else if (path is null)
        path = arg;
    else
        return Fail("Pass exactly one file or directory.");
}

var maxCompat = server switch { 2016 => 130, 2017 => 140, 2019 => 150, 2022 => 160, _ => 0 };
if (path is null || maxCompat == 0 || compat < 100 || compat > maxCompat || compat % 10 != 0)
    return Fail("Specify a supported server/compatibility pair and one input path. See --help.");

var findings = new List<Finding>();
var errors = new List<Finding>();
var count = 0;
try
{
    var root = Path.GetFullPath(path);
    if ((File.GetAttributes(root) & FileAttributes.ReparsePoint) != 0)
        return Fail("The input path must not be a symbolic link or junction.");

    var directory = Directory.Exists(root);
    var inputs = directory
        ? Directory.EnumerateFiles(root, "*", new EnumerationOptions
        {
            RecurseSubdirectories = true,
            AttributesToSkip = FileAttributes.ReparsePoint,
            IgnoreInaccessible = false
        }).Where(IsSql)
        : IsSql(root) ? [root] : Enumerable.Empty<string>();
    foreach (var input in inputs.Order(StringComparer.Ordinal))
    {
        count++;
        var name = (directory ? Path.GetRelativePath(root, input) : Path.GetFileName(input))
            .Replace(Path.DirectorySeparatorChar, '/');
        try
        {
            using var source = new StreamReader(input, new UTF8Encoding(false, true), detectEncodingFromByteOrderMarks: true);
            var parser = new TSql160Parser(initialQuotedIdentifiers: true);
            var document = parser.Parse(source, out var diagnostics);
            foreach (var diagnostic in diagnostics)
                errors.Add(new(name, diagnostic.Line, diagnostic.Column, "TSC002", "Parse error",
                    $"ScriptDom parser error {diagnostic.Number}. Validate the script or preprocess SQLCMD directives before scanning.", null));
            if (diagnostics.Count == 0)
                document.Accept(new Checks(name, new Target(server, compat), findings));
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or DecoderFallbackException)
        {
            errors.Add(new(name, 0, 0, "TSC001", "Read error", "Unable to read the SQL input.", null));
        }
    }
}
catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException or NotSupportedException)
{
    return Fail("Unable to open or enumerate the input path.");
}
if (count == 0)
    return Fail("No .sql input files found.");

var sorted = findings.OrderBy(x => x.File, StringComparer.Ordinal).ThenBy(x => x.Line).ThenBy(x => x.Column)
    .ThenBy(x => x.Rule, StringComparer.Ordinal).ToArray();
if (format == "json")
{
    Console.WriteLine(JsonSerializer.Serialize(new
    {
        schemaVersion = 1,
        target = new Target(server, compat),
        files = count,
        findings = sorted,
        errors
    }, new JsonSerializerOptions(JsonSerializerDefaults.Web) { WriteIndented = true, Encoder = JavaScriptEncoder.Default }));
}
else
{
    foreach (var row in sorted.Concat(errors))
        Console.WriteLine($"{row.File}:{row.Line}:{row.Column}: {row.Rule} {row.Feature}: {row.Message}");
    Console.WriteLine($"Scanned {count} SQL file(s): {sorted.Length} finding(s), {errors.Count} error(s).");
}
return errors.Count != 0 ? 2 : sorted.Length != 0 ? 1 : 0;

static bool IsSql(string p) => string.Equals(Path.GetExtension(p), ".sql", StringComparison.OrdinalIgnoreCase);
static int Fail(string message)
{
    Console.Error.WriteLine(message);
    return 2;
}
