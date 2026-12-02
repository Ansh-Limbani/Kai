using System.Text.Json;

namespace Kai.Core;

public sealed class TaskStore
{
    private readonly string _path;
    public TaskStore(string? path = null) => _path = path ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "KAI", "tasks.json");

    public async Task<IReadOnlyList<TaskRecord>> LoadAsync()
    {
        if (!File.Exists(_path)) return [];
        try { return JsonSerializer.Deserialize<List<TaskRecord>>(await File.ReadAllTextAsync(_path)) ?? []; }
        catch { return []; }
    }

    public async Task AppendAsync(TaskRecord record)
    {
        var records = (await LoadAsync()).TakeLast(49).ToList();
        records.Add(record);
        var parent = Path.GetDirectoryName(_path);
        if (!string.IsNullOrWhiteSpace(parent)) Directory.CreateDirectory(parent);
        var temporaryPath = $"{_path}.{Guid.NewGuid():N}.tmp";
        try
        {
            await File.WriteAllTextAsync(temporaryPath, JsonSerializer.Serialize(records, new JsonSerializerOptions { WriteIndented = true }));
            File.Move(temporaryPath, _path, overwrite: true);
        }
        finally
        {
            if (File.Exists(temporaryPath)) File.Delete(temporaryPath);
        }
    }
}
