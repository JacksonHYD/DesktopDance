using System;
using System.IO;
using System.Text.Json;

namespace DesktopDance
{
    /// <summary>逐帧保存描边上的点。应用只渲染桌面图标。</summary>
    internal sealed class NaiwaOutline
    {
        public static NaiwaOutline Clip { get; } = new NaiwaOutline();

        readonly record struct HeadBasis(Vec Origin, Vec Across, Vec Up)
        {
            public double Determinant => Across.X * Up.Y - Across.Y * Up.X;

            public static HeadBasis Between(HeadBasis a, HeadBasis b, double t) =>
                new HeadBasis(M.Lerp(a.Origin, b.Origin, t), M.Lerp(a.Across, b.Across, t), M.Lerp(a.Up, b.Up, t));

            public Vec ToLocal(Vec point)
            {
                Vec d = point - Origin;
                return new Vec((d.X * Up.Y - d.Y * Up.X) / Determinant,
                               (Across.X * d.Y - Across.Y * d.X) / Determinant);
            }

            public Vec ToStage(Vec local) => Origin + Across * local.X + Up * local.Y;
        }

        readonly record struct Frame(int StartMs, Vec[] Points, HeadBasis Head, double[] EyeAlpha);

        readonly Frame[] frames;
        readonly int width, height, outerCount, faceCount, headRear, headFront, durationMs;

        // 默认节拍为 120 BPM，按原动图时长播放。音乐和速度滑块共用原有节拍时钟。
        public double Beats => durationMs / 500.0;
        public static int DisplayCount(int sourceCount, int requested) => sourceCount > 0 ? Math.Max(64, requested) : 0;

        NaiwaOutline()
        {
            using Stream stream = typeof(NaiwaOutline).Assembly.GetManifestResourceStream("naiwa-outline.json")
                ?? throw new InvalidDataException("The Laughing Frog outline was not embedded.");
            using var document = JsonDocument.Parse(stream);
            JsonElement root = document.RootElement;
            width = root.GetProperty("width").GetInt32();
            height = root.GetProperty("height").GetInt32();
            outerCount = root.GetProperty("outerCount").GetInt32();
            faceCount = root.GetProperty("faceCount").GetInt32();
            JsonElement headSlots = root.GetProperty("headSlots");
            headRear = headSlots[0].GetInt32();
            int headCrown = headSlots[1].GetInt32();
            headFront = headSlots[2].GetInt32();
            JsonElement rows = root.GetProperty("frames");
            JsonElement eyeOpacity = root.GetProperty("eyeAlpha");
            frames = new Frame[rows.GetArrayLength()];
            int pointCount = (rows[0].GetArrayLength() - 1) / 2;
            if (width <= 0 || height <= 0 || faceCount < 1 || pointCount <= outerCount + faceCount
                || headRear < 0 || headRear >= headCrown || headCrown >= headFront || headFront >= outerCount
                || eyeOpacity.GetArrayLength() != frames.Length)
                throw new InvalidDataException("Invalid Laughing Frog outline dimensions.");
            int elapsed = 0, frame = 0;
            foreach (JsonElement row in rows.EnumerateArray())
            {
                int delay = row[0].GetInt32();
                if (delay <= 0 || row.GetArrayLength() != 1 + 2 * pointCount)
                    throw new InvalidDataException("Invalid Laughing Frog outline frame.");
                var points = new Vec[pointCount];
                for (int i = 0; i < points.Length; i++)
                    points[i] = new Vec(row[2 * i + 1].GetInt32() - width * 0.5, height * 0.5 - row[2 * i + 2].GetInt32());
                Vec neck = (points[headRear] + points[headFront]) * 0.5;
                var head = new HeadBasis(neck, points[headRear] - points[headFront], points[headCrown] - neck);
                if (Math.Abs(head.Determinant) < 1)
                    throw new InvalidDataException("Degenerate Laughing Frog head anchors.");
                JsonElement eyeRow = eyeOpacity[frame];
                var eyeAlpha = new double[eyeRow.GetArrayLength()];
                if (eyeAlpha.Length <= 0 || eyeAlpha.Length >= faceCount)
                    throw new InvalidDataException("Invalid Laughing Frog eye tracks.");
                for (int i = 0; i < eyeAlpha.Length; i++)
                    eyeAlpha[i] = M.Clamp(eyeRow[i].GetInt32() / 100.0, 0, 1);
                frames[frame++] = new Frame(elapsed, points, head, eyeAlpha);
                elapsed += delay;
            }
            durationMs = elapsed;
        }

        public Pose[] Poses(int count, double beat, RectD stage, double iconSize, double amplitude)
        {
            double time = beat * 500 % durationMs;
            if (time < 0) time += durationMs;
            int i = 0;
            while (i + 1 < frames.Length && frames[i + 1].StartMs <= time) i++;
            Frame from = frames[i], to = frames[(i + 1) % frames.Length];
            double until = i + 1 == frames.Length ? durationMs : to.StartMs;
            double mix = (time - from.StartMs) / (until - from.StartMs);

            // 幅度调整整幅轮廓的大小，保留动图里各部位的相对位置。
            double zoom = amplitude < 1 ? M.Lerp(0.76, 0.94, M.Clamp((amplitude - 0.3) / 0.7, 0, 1))
                                        : M.Lerp(0.94, 1, M.Clamp(amplitude - 1, 0, 1));
            double fit = Math.Min(stage.W / width, stage.H / height) * zoom;
            double scale = Math.Min(0.68, fit * height / (iconSize * (16 + 0.22 * count)));
            double faceScale = Math.Min(scale * 0.68, fit * 6.3 / iconSize);
            var center = new Vec(stage.MidX, stage.MidY);
            int faceStart = from.Points.Length - faceCount;
            int visibleFace = Math.Min(faceCount, Math.Max(0, Math.Min(count - 6, count / 3)));
            int bodyCount = count - visibleFace;
            int insideCount = faceStart - outerCount;
            int placeOnOuter = Math.Max(bodyCount - insideCount, Math.Max(1, (int)M.Round(bodyCount * 0.72)));
            HeadBasis head = HeadBasis.Between(from.Head, to.Head, mix);
            bool OnHead(int index) => index >= headRear && index <= headFront;
            // 头部轮廓与五官共用头顶和两个颈部锚点，在同一坐标系里过渡。
            Vec PointAt(int index, double? localMix = null)
            {
                if (!OnHead(index) && index < faceStart)
                    return M.Lerp(from.Points[index], to.Points[index], mix);
                Vec start = from.Head.ToLocal(from.Points[index]);
                Vec end = to.Head.ToLocal(to.Points[index]);
                return head.ToStage(M.Lerp(start, end, localMix ?? mix));
            }
            var face = new Vec[visibleFace];
            var opacity = new double[visibleFace];
            for (int j = 0; j < face.Length; j++)
            {
                int slot = j * faceCount / visibleFace;
                double a = slot < from.EyeAlpha.Length ? from.EyeAlpha[slot] : 1;
                double b = slot < to.EyeAlpha.Length ? to.EyeAlpha[slot] : 1;
                opacity[j] = M.Lerp(a, b, mix);
                // Between visible and occluded frames, let the head carry the same local eye point while it fades.
                double t = a == 0 && b > 0 ? 1 : b == 0 && a > 0 ? 0 : mix;
                face[j] = PointAt(faceStart + slot, t);
            }

            var poses = new Pose[count];
            for (int j = 0; j < count; j++)
            {
                if (j >= bodyCount)
                {
                    int slot = j - bodyCount;
                    poses[j] = new Pose(center + face[slot] * fit, 0, faceScale, faceScale, opacity[slot], j);
                    continue;
                }
                Vec point;
                double bodyScale = scale;
                if (j < placeOnOuter)
                {
                    double slot = (double)j * outerCount / placeOnOuter;
                    int index = (int)M.Round(slot) % outerCount;
                    point = PointAt(index);
                    if (OnHead(index)) bodyScale *= 0.72;
                    if (placeOnOuter > outerCount)
                    {
                        int left = (int)slot;
                        int right = (left + 1) % outerCount;
                        point = M.Lerp(PointAt(left), PointAt(right), slot - left);
                    }
                }
                else
                {
                    int index = outerCount + j - placeOnOuter;
                    point = PointAt(index);
                }
                poses[j] = new Pose(center + point * fit, 0, bodyScale, bodyScale, 1, j);
            }
            return poses;
        }
    }
}
