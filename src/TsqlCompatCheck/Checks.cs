using Microsoft.SqlServer.TransactSql.ScriptDom;

namespace TsqlCompatCheck;

internal record Target(int Server, int Compatibility);
internal record Finding(string File, int Line, int Column, string Rule, string Feature, string Message, string? Reference);

internal sealed class Checks(string file, Target target, List<Finding> findings) : TSqlFragmentVisitor
{
    private const string Docs = "https://learn.microsoft.com/sql/t-sql/functions/";
    private const string Split = Docs + "string-split-transact-sql";
    private const string Agg = Docs + "string-agg-transact-sql";

    public override void ExplicitVisit(OpenJsonTableReference node)
    {
        Level(node, "TSC101", "OPENJSON", 130, Docs + "openjson-transact-sql");
        base.ExplicitVisit(node);
    }

    public override void ExplicitVisit(GlobalFunctionTableReference node)
    {
        TableFunction(node, node.Name.Value, node.Parameters.Count);
        base.ExplicitVisit(node);
    }

    public override void ExplicitVisit(SchemaObjectFunctionTableReference node)
    {
        if (node.SchemaObject.Identifiers.Count == 1)
            TableFunction(node, node.SchemaObject.BaseIdentifier.Value, node.Parameters.Count);
        base.ExplicitVisit(node);
    }

    private void TableFunction(TSqlFragment node, string name, int arity)
    {
        if (EqualsName(name, "STRING_SPLIT"))
        {
            Level(node, "TSC102", "STRING_SPLIT", 130, Split);
            if (arity >= 3)
                Engine(node, "TSC202", "STRING_SPLIT with enable_ordinal", 2022, Split);
        }
        if (EqualsName(name, "GENERATE_SERIES"))
        {
            var reference = Docs + "generate-series-transact-sql";
            // A single actionable finding: upgrading the engine comes first.
            if (target.Server < 2022)
                Engine(node, "TSC203", "GENERATE_SERIES", 2022, reference);
            else
                Level(node, "TSC103", "GENERATE_SERIES", 160, reference);
        }
    }

    public override void ExplicitVisit(FunctionCall node)
    {
        if (node.CallTarget is null)
        {
            var name = node.FunctionName.Value;
            if (EqualsName(name, "STRING_AGG"))
            {
                if (target.Server < 2017)
                    Engine(node, "TSC201", "STRING_AGG", 2017, Agg);
                else if (node.WithinGroupClause is not null)
                    Level(node, "TSC104", "STRING_AGG WITHIN GROUP", 110, Agg);
            }
            if (EqualsName(name, "DATETRUNC"))
                Engine(node, "TSC204", "DATETRUNC", 2022, Docs + "datetrunc-transact-sql");
        }
        base.ExplicitVisit(node);
    }

    private void Level(TSqlFragment node, string rule, string feature, int minimum, string reference)
    {
        if (target.Compatibility < minimum)
            Add(node, rule, feature, $"Requires database compatibility level {minimum}+; target is {target.Compatibility}.", reference);
    }

    private void Engine(TSqlFragment node, string rule, string feature, int minimum, string reference)
    {
        if (target.Server < minimum)
            Add(node, rule, feature, $"Requires SQL Server {minimum}+; target is {target.Server}.", reference);
    }

    private void Add(TSqlFragment node, string rule, string feature, string message, string reference) =>
        findings.Add(new(file, node.StartLine, node.StartColumn, rule, feature, message, reference));

    private static bool EqualsName(string left, string right) => string.Equals(left, right, StringComparison.OrdinalIgnoreCase);
}
