// SPDX-License-Identifier: GPL-3.0-or-later
// Толькі для Steam 22568280. Cecil чытае зборку як даныя і не запускае гульню.
using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Collections.Generic;
using Mono.Cecil;
using Mono.Cecil.Cil;

static class DeathHowl
{
    // Ключ фрагмента, нумар метаду ў MethodDef і нумар інструкцыі ў арыгінале.
    // Адзін фрагмент можа сустракацца ў некалькіх галінах метаду.
    static readonly int[,] Sites = {
        {36, 413, 401}, {37, 7298, 64}, {38, 481, 103}, {39, 481, 135},
        {40, 481, 145}, {41, 495, 12}, {42, 495, 21}, {43, 495, 43},
        {44, 495, 51}, {45, 495, 73}, {46, 495, 95}, {47, 495, 105},
        {48, 504, 0}, {49, 517, 0}, {50, 517, 4}, {51, 524, 5},
        {52, 524, 16}, {53, 531, 15}, {54, 531, 57}, {55, 531, 71},
        {56, 531, 79}, {57, 556, 0}, {58, 640, 0}, {59, 640, 5},
        {60, 653, 0}, {61, 653, 5}, {62, 714, 13}, {62, 714, 21},
        {63, 718, 55}, {64, 779, 0}, {65, 818, 0}, {66, 826, 0},
        {67, 865, 8}, {68, 865, 12}, {69, 878, 3}, {70, 878, 11},
        {71, 882, 0}, {72, 882, 2}, {73, 887, 0}, {74, 909, 0},
        {75, 925, 0}, {76, 929, 0}, {77, 958, 10}, {78, 958, 13},
        {79, 972, 0}, {80, 991, 0}, {81, 1023, 5}, {82, 1056, 0},
        {83, 1071, 21}, {84, 1071, 30}, {85, 1123, 0}, {86, 3137, 15},
        {87, 3465, 94}, {88, 3912, 2}, {89, 11792, 217},
    };

    static MethodDefinition Method(ModuleDefinition module, int rid)
    {
        return (MethodDefinition)module.LookupToken(new MetadataToken(TokenType.Method, (uint)rid));
    }

    static void EnableEnglish(ModuleDefinition module, int rid, int index)
    {
        var op = Method(module, rid).Body.Instructions[index];
        if (op.OpCode != OpCodes.Ldstr || (string)op.Operand != "en")
            throw new InvalidDataException("Невядомы моўны слот");
        op.Operand = "";
    }

    static void LongBranches(MethodDefinition m)
    {
        foreach (var ins in m.Body.Instructions)
        {
            if (ins.OpCode.OperandType != OperandType.ShortInlineBrTarget) continue;
            string code  =  ins.OpCode.Code.ToString();
            ins.OpCode = (OpCode)typeof(OpCodes).GetField(code.Substring(0, code.Length - 2)).GetValue(null);
        }
    }

    static bool IsCall(Instruction x, string type, string name)
    {
        var method = x.Operand as MethodReference;
        return (x.OpCode == OpCodes.Call || x.OpCode == OpCodes.Callvirt)
            && method != null && method.Name == name && method.DeclaringType.FullName == type;
    }

    static void AddLabels(ModuleDefinition module, MethodDefinition translate, string file, bool panel)
    {
        // Змяняем толькі дзве кропкі вываду. Поўны тэкст захоўваецца ў слоўніку.
        var cls = translate.DeclaringType;
        var str = module.TypeSystem.String;
        var lang = cls.Fields.Single(f => f.Name == "currentLanguageID" && f.IsStatic && f.FieldType.FullName == "System.String");
        var eq = (MethodReference)translate.Body.Instructions.First(i => IsCall(i, "System.String", "op_Equality")).Operand;
        string owner = panel ? "CharacterInfoPanel" : "UICard";
        var target = module.GetType(owner).Methods.Single(m => m.Name == (panel ? "Show" : "SetUp") && m.HasBody &&
            m.Body.Instructions.Any(i => i.OpCode == OpCodes.Ldfld && ((FieldReference)i.Operand).Name == "title"));
        var calls = target.Body.Instructions;
        var setter = calls.Single(i => IsCall(i, panel ? "UnityEngine.UI.Text" : "TMPro.TMP_Text", "set_text")
            && IsCall(panel ? i.Previous.Previous : i.Previous, "StringExtensions", "Translation")
            && (!panel || IsCall(i.Previous, "System.String", "ToUpper"))
            && (panel ? IsCall(i.Previous.Previous.Previous, "CharacterData", "get_Title") :
                i.Previous.Previous.OpCode == OpCodes.Ldfld &&
                ((FieldReference)i.Previous.Previous.Operand).FullName == "System.String CardData::title"));
        var method = new MethodDefinition(panel ? "BelarusianPanelTitle" : "BelarusianCardTitle",
            MethodAttributes.Assembly | MethodAttributes.HideBySig | MethodAttributes.Static, str);
        method.Parameters.Add(new ParameterDefinition("translated", ParameterAttributes.None, str));
        cls.Methods.Add(method);
        var il = method.Body.GetILProcessor();
        var fallback = il.Create(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Ldsfld, lang);
        il.Emit(OpCodes.Ldstr, "en");
        il.Emit(OpCodes.Call, eq);
        il.Emit(OpCodes.Brfalse, fallback);
        var used = new HashSet<string>();
        foreach (string line in File.ReadAllLines(file))
        {
            var fields = line.Split('\t');
            if (fields[0] != (panel ? "panel" : "card")) continue;
            var input = Encoding.UTF8.GetString(Convert.FromBase64String(fields[1]));
            var output = Encoding.UTF8.GetString(Convert.FromBase64String(fields[2]));
            if (!used.Add(input)) throw new InvalidDataException("Паўторны подпіс "+input);
            var next = il.Create(OpCodes.Nop);
            il.Emit(OpCodes.Ldarg_0);
            il.Emit(OpCodes.Ldstr, input);
            il.Emit(OpCodes.Call, eq);
            il.Emit(OpCodes.Brfalse_S, next);
            il.Emit(OpCodes.Ldstr, output);
            il.Emit(OpCodes.Ret);
            il.Append(next);
        }
        il.Append(fallback);
        if (panel) il.Emit(OpCodes.Callvirt, (MethodReference)setter.Previous.Operand);
        il.Emit(OpCodes.Ret);
        if (panel)
        {
            setter.Previous.OpCode = OpCodes.Call;
            setter.Previous.Operand = method;
        }
        else
        {
            LongBranches(target);
            var proc = target.Body.GetILProcessor();
            proc.InsertBefore(setter, proc.Create(OpCodes.Call, method));
        }
        if (used.Count == 0) throw new InvalidDataException("Пустая табліца подпісаў");
    }

    static void Main(string[] args)
    {
        if (args.Length != 2 && args.Length != 4) throw new ArgumentException();
        bool patch = args.Length == 4;
        using (var asm = AssemblyDefinition.ReadAssembly(args[0]))
        {
            var module = asm.MainModule;
            var translate = Method(module, 2545);
            if (translate.FullName.IndexOf("LocalizedDictionary::Translate(") < 0)
                throw new InvalidDataException("Невядомы метад перакладу");
            var lines = new List<string>();
            // Ад канца да пачатку, каб устаўкі не ссоўвалі наступныя індэксы.
            for (int i = Sites.GetLength(0) - 1; i >= 0; --i)
            {
                var method = Method(module, Sites[i,1]);
                var op = method.Body.Instructions[Sites[i,2]];
                if (op.OpCode != OpCodes.Ldstr) throw new InvalidDataException("Чакаўся радок");
                var bytes = Encoding.UTF8.GetBytes((string)op.Operand);
                lines.Add(Sites[i,0] + "\t" + Convert.ToBase64String(bytes));
                if (patch)
                {
                    LongBranches(method);
                    var il = method.Body.GetILProcessor();
                    il.InsertAfter(op, il.Create(OpCodes.Call, translate));
                }
            }
            lines.Reverse();
            File.WriteAllLines(args[1], lines);
            if (!patch) return;

            // Дазволіць пошук для en у слоўніку і падказцы пра ману.
            EnableEnglish(module, 2545, 1);
            EnableEnglish(module, 2550, 0);
            EnableEnglish(module, 2972, 20);
            AddLabels(module, translate, args[2], true);
            AddLabels(module, translate, args[2], false);
            asm.Write(args[3]);
        }
        using (var check = AssemblyDefinition.ReadAssembly(args[3]))
        {
            var cls = check.MainModule.GetType("LocalizedDictionary");
            foreach (var name in new[] {"BelarusianPanelTitle", "BelarusianCardTitle"})
            {
                var m = cls.Methods.Single(x => x.Name == name);
                if (m.Body.Instructions.Last().OpCode != OpCodes.Ret) throw new InvalidDataException();
            }
        }
    }
}
