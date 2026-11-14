using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;

if (args.Length < 1)
{
    Console.Error.WriteLine("usage: CheckBepInExRef <Daedalus.dll>");
    return 2;
}
var path = args[0];
using var fs = File.OpenRead(path);
using var pe = new PEReader(fs);
var mr = pe.GetMetadataReader();
string? bep = null;
Console.WriteLine("Assembly refs:");
foreach (var handle in mr.AssemblyReferences)
{
    var r = mr.GetAssemblyReference(handle);
    var name = mr.GetString(r.Name);
    var ver = r.Version.ToString();
    Console.WriteLine($"  {name} {ver}");
    if (name == "BepInEx") bep = ver;
}
if (bep == null)
{
    Console.Error.WriteLine("Daedalus.dll does not reference BepInEx");
    return 1;
}
var parts = bep.Split('.').Select(int.Parse).ToArray();
if (bep == "1.0.0.0" || parts[0] != 5 || parts[1] != 4)
{
    Console.Error.WriteLine($"Daedalus.dll references BepInEx {bep}, expected 5.4.x (not stub 1.0.0.0)");
    return 1;
}
Console.WriteLine($"OK: BepInEx {bep}");
return 0;
