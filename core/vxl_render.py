# -*- coding: utf-8 -*-
"""VXL 体素模型 → 2D 精灵（2026-12-26）。

载体（MapView 真图模式的体素载具 / 体素炮塔）：参考 vera20k
`assets/vxl_file.rs` / `vxl_decode.rs` / `hva_file.rs` / `vpl_file.rs` /
`render/vxl_raster.rs`（legacy 光栅路径）+ `render/vxl_normals.rs`。

格式要点（与参考实现逐条对齐）：
  · VXL 头 32B：magic `Voxel Animation\\0` + palette_count + limb_count +
    tailer_count + body_size；palette_count 段 ×770B（1 前缀 + 768 RGB + 1 后缀，
    内容只是信息，着色用 theater unit 盘）；limb 节头 28B（name[16] + limb_number
    + unk1 + unk2）；body；尾表 92B × tailer_count。
  · 尾表：span_start_off/span_end_off/data_span_off（相对 body 起点）+ scale f32 +
    transform 3×4 f32 + bounds 6 f32（lo_x,lo_y,lo_z,hi_x,hi_y,hi_z）+
    size_x,size_y,size_z,normals_mode（2=TS 36 项 / 4=RA2 245 项）。
  · 体素是**列式稀疏 span**：每个 (x,y) 列在 start_off 表里是 i32（-1=空列），
    相对 data_span_off；列内 `z_skip,count` 后接 count 组 `color,normal`，最后 1B
    dup_count（未用）。count=0 只跳 1B（dup_count）。
  · HVA（可选）：头 16B 名 + frame_count u32 + section_count u32 + section 名
    16B×N + 每帧每节 12 个 f32（3×4 行主序，平移在 [3],[7],[11]，乘 limb.scale）。
  · VPL（Voxel Palette Lookup, `voxels.vpl`）：16B 头（first/last_remap,
    num_sections, unk）+ 768B 盘 + num_sections×256 B 映射页；
    像素 = `pages[min(page, n-1)][color]`。

渲染（`render_vxl`，vera20k legacy 投影 + z-buffer）：
  · 相机矩阵是 gamemd 固定常量（`Mat4::from_cols_array` 的 f32 位模式抄自
    `vxl_raster.rs::voxel_camera_view`，不是精确 -60°/-45° 的 sin/cos）。
  · `facing` 先量化到 32 步：`step = ((((f16 >> 10) + 1) >> 1) & 0x1F)`；
    机体旋转 `RotateZ(step - 8)`（sin/cos 用零售 32 步表 `NATIVE_SIN_BY_STEP`）。
  · `draw_matrix = camera * body_facing(step)`；整块 `light = R^T * YR_WORLD_LIGHT`
    驱动 Blinn-Phong 光照页表（diffuse + Schlick 风格镜面，×16 取整 + 253..255
    强制 16 号环境页）。
  · 每 limb：`section_translate(bounds.lo) * bone(HVA 或 tailer transform) *
    section_scale(bounds/size)`，再左乘 draw_matrix。
  · 每个体素格点 (ix,iy,iz) 投影 → 屏幕 16.16 定点 → 画 fill_size 方块（等距相机
    下 fill=1），z-buffer 留近盖远；像素索引经 VPL 光照页映射；索引 0 = 透明。
  · 输出 `offset_x/offset_y`：sprite 左上角相对模型原点（= 单位/炮塔绘制锚点）。
"""
import math
import struct

VXL_MAGIC = b'Voxel Animation\x00'
SECTION_HEADER_SIZE = 28
SECTION_TAILER_SIZE = 92
VPL_PAGE = 256
SPRITE_MARGIN = 2
FP_SHIFT = 16
FP_SCALE = 65536.0


def _f32(bits):
    """f32 位模式 → float（保留 gamemd 常量的精确位值）。"""
    return struct.unpack('<f', struct.pack('<I', bits & 0xFFFFFFFF))[0]


# vera20k `vxl_raster.rs::voxel_camera_view`（原版启动期 setters 的位值）：
# 行主序 3×4（第 4 列恒 0）。
_CAMERA_ROWS = (
    (_f32(0x3f354bfb), _f32(0x3f34bdcf), _f32(0x00000000), 0.0),
    (_f32(0xbeb4d24b), _f32(0x3eb56087), _f32(0x3f5dab76), 0.0),
    (_f32(0x3f1c80e9), _f32(0xbf1cfc05), _f32(0x3f000e82), 0.0),
)
# `VXL_LightDirection_Setup` 的世界光（model space 前是 R^T * world）。
_WORLD_LIGHT = (_f32(0xbeffffff), _f32(0xbf3504e6), _f32(0x3effffed))

# 零售 32 步 sin/cos 表（`util/native_trig.rs`，索引 k+31；k ∈ -8..23 用到 23..54）。
_SIN_BY_STEP = (
    0xBE47C5C1, 0xBEC3EF15, 0xBF0E39D9, 0xBF3504F3, 0xBF54DB31, 0xBF6C835E, 0xBF7B14BE, 0xBF800000,
    0xBF7B14BE, 0xBF6C835E, 0xBF54DB31, 0xBF3504F3, 0xBF0E39D9, 0xBEC3EF15, 0xBE47C5C1, 0x250D3000,
    0x3E47C5C1, 0x3EC3EF15, 0x3F0E39D9, 0x3F3504F3, 0x3F54DB31, 0x3F6C835E, 0x3F7B14BE, 0x3F800000,
    0x3F7B14BE, 0x3F6C835E, 0x3F54DB31, 0x3F3504F3, 0x3F0E39D9, 0x3EC3EF15, 0x3E47C5C1, 0x00000000,
    0xBE463B4C, 0xBEC33544, 0xBF0DE638, 0xBF34BDCF, 0xBF54A346, 0xBF6C5CD3, 0xBF7B010E, 0xBF7FFFEC,
    0xBF7B2847, 0xBF6CA9C4, 0xBF5512FA, 0xBF354BFB, 0xBF0E8D65, 0xBEC4A8C7, 0xBE495018, 0xBAC90FD5,
    0x3E463B4C, 0x3EC33544, 0x3F0DE638, 0x3F34BDCF, 0x3F54A346, 0x3F6C5CD3, 0x3F7B010E, 0x3F7FFFEC,
    0x3F7B2847, 0x3F6CA9C4, 0x3F5512FA, 0x3F354BFB, 0x3F0E8D65, 0x3EC4A8C7, 0x3E495018,
)
_COS_BY_STEP = (
    0x3F7B14BE, 0x3F6C835E, 0x3F54DB31, 0x3F3504F3, 0x3F0E39D9, 0x3EC3EF15, 0x3E47C5C1, 0xA58D3000,
    0xBE47C5C1, 0xBEC3EF15, 0xBF0E39D9, 0xBF3504F3, 0xBF54DB31, 0xBF6C835E, 0xBF7B14BE, 0xBF800000,
    0xBF7B14BE, 0xBF6C835E, 0xBF54DB31, 0xBF3504F3, 0xBF0E39D9, 0xBEC3EF15, 0xBE47C5C1, 0x250D3000,
    0x3E47C5C1, 0x3EC3EF15, 0x3F0E39D9, 0x3F3504F3, 0x3F54DB31, 0x3F6C835E, 0x3F7B14BE, 0x3F800000,
    0x3F7B2847, 0x3F6CA9C4, 0x3F5512FA, 0x3F354BFB, 0x3F0E8D65, 0x3EC4A8C7, 0x3E495018, 0x3AC90FD5,
    0xBE463B4C, 0xBEC33544, 0xBF0DE638, 0xBF34BDCF, 0xBF54A346, 0xBF6C5CD3, 0xBF7B010E, 0xBF7FFFEC,
    0xBF7B2847, 0xBF6CA9C4, 0xBF5512FA, 0xBF354BFB, 0xBF0E8D65, 0xBEC4A8C7, 0xBE495018, 0xBAC90FD5,
    0x3E463B4C, 0x3EC33544, 0x3F0DE638, 0x3F34BDCF, 0x3F54A346, 0x3F6C5CD3, 0x3F7B010E,
)

_RA2_NORMALS = (
    (0.526578, -0.359621, -0.770317), (0.150482, 0.435984, 0.887284), (0.414195, 0.738255, -0.532374),
    (0.075152, 0.916249, -0.393498), (-0.316149, 0.930736, -0.183793), (-0.773819, 0.623334, -0.11251),
    (-0.900842, 0.428537, -0.069568), (-0.998942, -0.010971, 0.044665), (-0.979761, -0.15767, -0.123324),
    (-0.911274, -0.362371, -0.19562), (-0.624069, -0.720941, -0.301301), (-0.310173, -0.809345, -0.498752),
    (0.146613, -0.815819, -0.559414), (-0.716516, -0.694356, -0.066888), (0.503972, -0.114202, -0.856137),
    (0.455491, 0.872627, -0.176211), (-0.00501, -0.114373, -0.993425), (-0.104675, -0.327701, -0.938965),
    (0.560412, 0.752589, -0.345756), (-0.060576, 0.821628, -0.566796), (-0.302341, 0.797007, -0.522847),
    (-0.671543, 0.67074, -0.314863), (-0.778401, -0.128357, 0.614505), (-0.92405, 0.278382, -0.261985),
    (-0.699773, -0.550491, -0.455278), (-0.568248, -0.517189, -0.640008), (0.054098, -0.932864, -0.356143),
    (0.758382, 0.572893, -0.310888), (0.00362, 0.305026, -0.952337), (-0.06085, -0.986886, -0.149511),
    (0.63523, 0.045478, -0.770983), (0.521705, 0.241309, -0.818287), (0.269404, 0.635425, -0.723641),
    (0.045676, 0.672754, -0.738455), (-0.180511, 0.674657, -0.715719), (-0.397131, 0.63664, -0.661042),
    (-0.552004, 0.472515, -0.687038), (-0.77217, 0.08309, -0.62996), (-0.669819, -0.119533, -0.73284),
    (-0.540455, -0.318444, -0.778782), (-0.386135, -0.522789, -0.759994), (-0.261466, -0.688567, -0.676395),
    (-0.019412, -0.696103, -0.71768), (0.303569, -0.481844, -0.821993), (0.681939, -0.195129, -0.7049),
    (-0.244889, -0.116562, -0.962519), (0.800759, -0.022979, -0.598546), (-0.370275, 0.095584, -0.923991),
    (-0.330671, -0.326578, -0.88544), (-0.16322, -0.527579, -0.833679), (0.12639, -0.313146, -0.941257),
    (0.349548, -0.272226, -0.896498), (0.239918, -0.085825, -0.966992), (0.390845, 0.081537, -0.916838),
    (0.255267, 0.268697, -0.928785), (0.146245, 0.480438, -0.864749), (-0.326016, 0.478456, -0.815349),
    (-0.469682, -0.112519, -0.875636), (0.81844, -0.25852, -0.513151), (-0.474318, 0.292238, -0.830433),
    (0.778943, 0.395842, -0.486371), (0.624094, 0.393773, -0.67487), (0.740886, 0.203834, -0.639953),
    (0.480217, 0.565768, -0.670297), (0.38093, 0.424535, -0.821378), (-0.093422, 0.501124, -0.860318),
    (-0.236485, 0.296198, -0.925387), (-0.131531, 0.093959, -0.986849), (-0.823562, 0.295777, -0.484006),
    (0.611066, -0.624304, -0.486664), (0.069496, -0.52033, -0.851133), (0.226522, -0.664879, -0.711775),
    (0.471308, -0.568904, -0.673957), (0.388425, -0.742624, -0.54556), (0.783675, -0.480729, -0.393385),
    (0.962394, 0.135676, -0.235349), (0.876607, 0.172034, -0.449406), (0.633405, 0.589793, -0.500941),
    (0.182276, 0.800658, -0.570721), (0.177003, 0.764134, 0.620297), (-0.544016, 0.675515, -0.497721),
    (-0.679297, 0.286467, -0.675642), (-0.590391, 0.091369, -0.801929), (-0.82436, -0.133124, -0.550189),
    (-0.715794, -0.334542, -0.612961), (0.174286, -0.892484, 0.416049), (-0.082528, -0.837123, -0.540753),
    (0.283331, -0.880874, -0.379189), (0.675134, -0.426627, -0.601817), (0.84372, -0.512335, -0.160156),
    (0.977304, -0.098556, -0.18752), (0.846295, 0.522672, -0.102947), (0.677141, 0.721325, -0.145501),
    (0.320965, 0.870892, -0.372194), (-0.178978, 0.911533, -0.370236), (-0.447169, 0.826701, -0.341474),
    (-0.703203, 0.496328, -0.509081), (-0.977181, 0.063563, -0.202674), (-0.87817, -0.412938, 0.241455),
    (-0.835831, -0.35855, -0.415728), (-0.499174, -0.693433, -0.519592), (-0.188789, -0.923753, -0.333225),
    (0.192254, -0.969361, -0.152896), (0.51594, -0.783907, -0.345392), (0.905925, -0.300952, -0.297871),
    (0.991112, -0.127746, 0.037107), (0.995135, 0.098424, -0.004383), (0.760123, 0.646277, 0.067367),
    (0.205221, 0.95958, -0.192591), (-0.04275, 0.979513, -0.196791), (-0.438017, 0.898927, 0.008492),
    (-0.821994, 0.480785, -0.305239), (-0.899917, 0.08171, -0.428337), (-0.926612, -0.144618, -0.347096),
    (-0.79366, -0.557792, -0.242839), (-0.43135, -0.847779, -0.308558), (-0.005492, -0.965, 0.262193),
    (0.587905, -0.804026, -0.08894), (0.699493, -0.667686, -0.254765), (0.889303, 0.359795, -0.282291),
    (0.780972, 0.197037, 0.592672), (0.520121, 0.506696, 0.687557), (0.403895, 0.693961, 0.59606),
    (-0.154983, 0.899236, 0.40909), (-0.657338, 0.537168, 0.528543), (-0.746195, 0.334091, 0.575827),
    (-0.624952, -0.049144, 0.779115), (0.318141, -0.254715, 0.913185), (-0.555897, 0.405294, 0.725752),
    (-0.794434, 0.099406, 0.59916), (-0.640361, -0.689463, 0.338495), (-0.126713, -0.734095, 0.66712),
    (0.105457, -0.780817, 0.615795), (0.407993, -0.480916, 0.776055), (0.695136, -0.54512, 0.468647),
    (0.973191, -0.006489, 0.229908), (0.946894, 0.317509, -0.050799), (0.563583, 0.825612, 0.027183),
    (0.325773, 0.945423, 0.006949), (-0.171821, 0.985097, -0.007815), (-0.670441, 0.739939, 0.054769),
    (-0.822981, 0.554962, 0.121322), (-0.966193, 0.117857, 0.229307), (-0.953769, -0.294704, 0.058945),
    (-0.864387, -0.502728, -0.010015), (-0.530609, -0.842006, -0.097366), (-0.162618, -0.984075, 0.071772),
    (0.081447, -0.996011, 0.036439), (0.745984, -0.665963, 0.000762), (0.942057, -0.329269, -0.064106),
    (0.939702, -0.28109, 0.194803), (0.771214, 0.55067, 0.319363), (0.641348, 0.73069, 0.234021),
    (0.080682, 0.996691, 0.009879), (-0.046725, 0.976643, 0.209725), (-0.531076, 0.821001, 0.209562),
    (-0.695815, 0.65599, 0.292435), (-0.976122, 0.216709, -0.014913), (-0.961661, -0.144129, 0.233314),
    (-0.772084, -0.613647, 0.165299), (-0.4496, -0.83606, 0.314426), (-0.3927, -0.914616, 0.096247),
    (0.390589, -0.91947, 0.04489), (0.582529, -0.799198, 0.148127), (0.866431, -0.489812, 0.096864),
    (0.904587, 0.111498, 0.41145), (0.953537, 0.23233, 0.191806), (0.497311, 0.770803, 0.398177),
    (0.194066, 0.95632, 0.218611), (0.422876, 0.882276, 0.206797), (-0.373797, 0.849566, 0.372174),
    (-0.534497, 0.714023, 0.4522), (-0.881827, 0.23716, 0.407598), (-0.904948, -0.014069, 0.425289),
    (-0.751827, -0.512817, 0.414458), (-0.501015, -0.697917, 0.511758), (-0.23519, -0.925923, 0.295555),
    (0.228983, -0.95394, 0.193819), (0.734025, -0.634898, 0.241062), (0.913753, -0.063253, -0.401316),
    (0.905735, -0.161487, 0.391875), (0.85893, 0.342446, 0.380749), (0.624486, 0.607581, 0.490777),
    (0.289264, 0.857479, 0.425508), (0.069968, 0.902169, 0.425671), (-0.28618, 0.9407, 0.182165),
    (-0.574013, 0.805119, -0.149309), (0.111258, 0.099718, -0.988776), (-0.305393, -0.944228, -0.12316),
    (-0.601166, -0.789576, 0.123163), (-0.290645, -0.81214, 0.505919), (-0.06492, -0.877163, 0.475785),
    (0.408301, -0.862216, 0.299789), (0.566097, -0.725566, 0.391264), (0.839364, -0.427387, 0.335869),
    (0.8189, -0.041305, 0.572448), (0.719784, 0.414997, 0.556497), (0.881744, 0.45027, 0.140659),
    (0.401823, -0.89822, -0.178152), (-0.05402, 0.791344, 0.60898), (-0.293774, 0.763994, 0.574465),
    (-0.450798, 0.610347, 0.651351), (-0.638221, 0.186694, 0.746873), (-0.87287, -0.257127, 0.414708),
    (-0.587257, -0.52171, 0.618828), (-0.353658, -0.641974, 0.680291), (0.041649, -0.611273, 0.790323),
    (0.348342, -0.779183, 0.521087), (0.499167, -0.622441, 0.602826), (0.790019, -0.303831, 0.5325),
    (0.660118, 0.060733, 0.748702), (0.604921, 0.294161, 0.73996), (0.385697, 0.379346, 0.841032),
    (0.239693, 0.207876, 0.948332), (0.012623, 0.258532, 0.96592), (-0.100557, 0.457147, 0.883688),
    (0.046967, 0.628588, 0.776319), (-0.430391, -0.445405, 0.785097), (-0.434291, -0.196228, 0.879139),
    (-0.256637, -0.336867, 0.905902), (-0.131372, -0.15891, 0.978514), (0.102379, -0.208767, 0.972592),
    (0.195687, -0.450129, 0.871258), (0.627319, -0.423148, 0.653771), (0.687439, -0.171583, 0.705682),
    (0.27592, -0.021255, 0.960946), (0.459367, 0.157466, 0.874178), (0.285395, 0.583184, 0.760556),
    (-0.812174, 0.460303, 0.358461), (-0.189068, 0.641223, 0.743698), (-0.338875, 0.47648, 0.811252),
    (-0.920994, 0.347186, 0.176727), (0.040639, 0.024465, 0.998874), (-0.739132, -0.353747, 0.57319),
    (-0.603512, -0.286615, 0.74406), (-0.188676, -0.547059, 0.815554), (-0.026045, -0.39782, 0.917094),
    (0.267897, -0.649041, 0.712023), (0.518246, -0.284891, 0.806386), (0.493451, -0.066533, 0.867225),
    (-0.328188, 0.140251, 0.934143), (-0.328188, 0.140251, 0.934143), (-0.328188, 0.140251, 0.934143),
    (-0.328188, 0.140251, 0.934143), (-0.328188, 0.140251, 0.934143),
)
_TS_NORMALS = (
    (0.671214, 0.198492, -0.714194), (0.269643, 0.584394, -0.76536), (-0.040546, 0.096988, -0.994459),
    (-0.572428, -0.091914, -0.814787), (-0.171401, -0.57271, -0.801639), (0.362557, -0.302999, -0.881331),
    (0.810347, -0.348972, -0.470698), (0.103962, 0.938672, -0.328767), (-0.324047, 0.587669, -0.741376),
    (-0.800865, 0.340461, -0.492647), (-0.665498, -0.590147, -0.456989), (0.314767, -0.803002, -0.506073),
    (0.972629, 0.151076, -0.17655), (0.680291, 0.684236, -0.262727), (-0.520079, 0.827777, -0.210483),
    (-0.961644, -0.179001, -0.207847), (-0.262714, -0.937451, -0.228401), (0.219707, -0.971301, 0.091125),
    (0.923808, -0.229975, 0.306087), (-0.082489, 0.97066, 0.225866), (-0.591798, 0.69679, 0.405289),
    (-0.925296, 0.366601, 0.097111), (-0.705051, -0.687775, 0.172828), (0.7324, -0.680367, -0.026305),
    (0.855162, 0.374582, 0.358311), (0.473006, 0.83648, 0.276705), (-0.097617, 0.654112, 0.750072),
    (-0.904124, -0.153725, 0.398658), (-0.211916, -0.85809, 0.467732), (0.500227, -0.674408, 0.543091),
    (0.584539, -0.110249, 0.803841), (0.437373, 0.454644, 0.775889), (-0.042441, 0.083318, 0.995619),
    (-0.596251, 0.220132, 0.772028), (-0.506455, -0.396977, 0.765449), (0.070569, -0.478474, 0.875262),
)


def _sin_cos_by_step(step):
    """零售 32 步表查 sin/cos（`step` ∈ -31..31）。"""
    k = int(step) + 31
    return _f32(_SIN_BY_STEP[k]), _f32(_COS_BY_STEP[k])


# --------------------------------------------------------------------------- #
# 矩阵：3×4 行主序（第 4 行隐含 0,0,0,1）
# --------------------------------------------------------------------------- #
def _mat_mul(a, b):
    """3×4 × 3×4（4×4 齐次，隐含第 4 行 0,0,0,1）。"""
    out = []
    for r in range(3):
        a0, a1, a2, a3 = a[r]
        out.append((
            a0 * b[0][0] + a1 * b[1][0] + a2 * b[2][0],
            a0 * b[0][1] + a1 * b[1][1] + a2 * b[2][1],
            a0 * b[0][2] + a1 * b[1][2] + a2 * b[2][2],
            a0 * b[0][3] + a1 * b[1][3] + a2 * b[2][3] + a3,
        ))
    return tuple(tuple(r) for r in out)


def _mat_point(m, x, y, z):
    r0, r1, r2 = m
    return (r0[0] * x + r0[1] * y + r0[2] * z + r0[3],
            r1[0] * x + r1[1] * y + r1[2] * z + r1[3],
            r2[0] * x + r2[1] * y + r2[2] * z + r2[3])


def _mat_vec(m, x, y, z):
    r0, r1, r2 = m
    return (r0[0] * x + r0[1] * y + r0[2] * z,
            r1[0] * x + r1[1] * y + r1[2] * z,
            r2[0] * x + r2[1] * y + r2[2] * z)


def _mat_translate(x, y, z):
    return ((1.0, 0.0, 0.0, x), (0.0, 1.0, 0.0, y), (0.0, 0.0, 1.0, z))


def _mat_scale(x, y, z):
    return ((x, 0.0, 0.0, 0.0), (0.0, y, 0.0, 0.0), (0.0, 0.0, z, 0.0))


def _hva_to_mat(raw, limb_scale):
    """HVA 3×4 行主序 → 矩阵（平移 [3],[7],[11] 乘 limb.scale）。"""
    return (
        (raw[0], raw[1], raw[2], raw[3] * limb_scale),
        (raw[4], raw[5], raw[6], raw[7] * limb_scale),
        (raw[8], raw[9], raw[10], raw[11] * limb_scale),
    )


# --------------------------------------------------------------------------- #
# 解析
# --------------------------------------------------------------------------- #
def parse_vxl(data):
    """VXL → `{'limbs': [{name, scale, bounds, transform, size_x/y/z,
    normals_mode, voxels: [(x, y, z, color, normal), ...]}]}`；坏文件 → None。"""
    if not data or len(data) < 32 or bytes(data[:16]) != VXL_MAGIC:
        return None
    palette_count, limb_count, tailer_count, body_size = struct.unpack_from('<IIII', data, 16)
    if limb_count == 0:
        return None
    sections_start = 32 + palette_count * 770
    body_start = sections_start + limb_count * SECTION_HEADER_SIZE
    tailers_start = body_start + body_size
    if tailers_start + tailer_count * SECTION_TAILER_SIZE > len(data):
        return None
    limbs = []
    for i in range(limb_count):
        hoff = sections_start + i * SECTION_HEADER_SIZE
        name = bytes(data[hoff:hoff + 16]).split(b'\x00', 1)[0].decode('latin-1', 'replace')
        limb_number = struct.unpack_from('<I', data, hoff + 16)[0]
        if limb_number >= tailer_count:
            continue
        toff = tailers_start + limb_number * SECTION_TAILER_SIZE
        span_start_off, span_end_off, data_span_off = struct.unpack_from('<III', data, toff)
        scale = struct.unpack_from('<f', data, toff + 12)[0]
        transform = struct.unpack_from('<12f', data, toff + 16)
        bounds = struct.unpack_from('<6f', data, toff + 64)
        size_x, size_y, size_z, normals_mode = struct.unpack_from('<4B', data, toff + 88)
        voxels = _decode_limb(data, body_start, span_start_off, span_end_off,
                              data_span_off, size_x, size_y, size_z)
        limbs.append({
            'name': name, 'scale': scale, 'transform': transform, 'bounds': bounds,
            'size_x': size_x, 'size_y': size_y, 'size_z': size_z,
            'normals_mode': normals_mode, 'voxels': voxels,
        })
    return {'limbs': limbs}


def _decode_limb(data, body_start, span_start_off, span_end_off, data_span_off,
                 size_x, size_y, size_z):
    """列式 span 解码（`vxl_decode.rs::decode_limb_voxels` 同序）。"""
    col_count = size_x * size_y
    start_tbl = body_start + span_start_off
    data_base = body_start + data_span_off
    n = len(data)
    if start_tbl + col_count * 4 > n:
        return []
    voxels = []
    for col_idx in range(col_count):
        col_start = struct.unpack_from('<i', data, start_tbl + col_idx * 4)[0]
        if col_start < 0:
            continue
        x = col_idx % size_x
        y = col_idx // size_x
        pos = data_base + col_start
        z = 0
        guard = 0
        while z < size_z and guard < 4096:
            guard += 1
            if pos + 3 > n:
                break
            z_skip = data[pos]
            count = data[pos + 1]
            pos += 2
            z = min(255, z + z_skip)
            if count == 0:
                pos += 1
                continue
            if pos + count * 2 > n:
                break
            for v in range(count):
                vz = z + v
                if vz < size_z:
                    voxels.append((x, y, vz, data[pos + v * 2], data[pos + v * 2 + 1]))
            pos += count * 2 + 1          # dup_count
            z = min(255, z + count)
    return voxels


def parse_hva(data):
    """HVA → `{'frame_count', 'section_count', 'names', 'transforms'}`；坏 → None。

    `transforms[frame * section_count + section]` = 12 个 f32。
    """
    if not data or len(data) < 24:
        return None
    frame_count, section_count = struct.unpack_from('<II', data, 16)
    if section_count == 0:
        return None
    body = data[24:]
    need = section_count * 16
    if len(body) < need:
        return None
    names = [bytes(body[i * 16:(i + 1) * 16]).split(b'\x00', 1)[0].decode('latin-1', 'replace')
             for i in range(section_count)]
    mats = body[need:]
    total = frame_count * section_count
    if len(mats) < total * 48:
        return None
    transforms = [struct.unpack_from('<12f', mats, i * 48) for i in range(total)]
    return {'frame_count': frame_count, 'section_count': section_count,
            'names': names, 'transforms': transforms}


def parse_vpl(data):
    """VPL → `{'first_remap', 'last_remap', 'pages': [bytes(256), ...], 'num_sections'}`。"""
    if not data or len(data) < 16 + 768:
        return None
    first_remap, last_remap, num_sections, _unk = struct.unpack_from('<IIII', data, 0)
    pages_raw = data[16 + 768:]
    pages = [pages_raw[i * VPL_PAGE:(i + 1) * VPL_PAGE]
             for i in range(min(num_sections, len(pages_raw) // VPL_PAGE))]
    return {'first_remap': first_remap, 'last_remap': last_remap,
            'num_sections': num_sections, 'pages': pages}


# --------------------------------------------------------------------------- #
# 朝向 / 光照页
# --------------------------------------------------------------------------- #
def facing_step16(f16):
    """16 位 facing（存档单位记录 `+924`）→ 32 步体素朝向（`voxel_facing_step_u16`）。"""
    return ((((int(f16) & 0xFFFF) >> 10) + 1) >> 1) & 0x1F


def body_facing_matrix(step):
    """`voxel_body_facing(step)`：RotateZ(step - 8) 的零售表 sin/cos。"""
    sin, cos = _sin_cos_by_step(int(step) - 8)
    return ((cos, -sin, 0.0, 0.0), (sin, cos, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0))


# `util/lepton.rs::MODEL_UNITS_PER_LEPTON_BITS`（f64；1/(√(2·256²)/60)）
_MODEL_UNITS_PER_LEPTON = struct.unpack('<d', struct.pack('<Q', 0x3FC53694862E9021))[0]


def turret_pivot_screen_offset(turret_offset_leptons, step):
    """载具炮塔 pivot 的屏幕位移（像素；vera20k
    `turret_pivot_screen_offset_for_slope_state` 平地路径）。

    `TurretOffset=`（lepton）× 模型单位/L → 沿 X 轴；经 `camera*body_facing`
    变换后 `(x, -y)`（+X 右、+Y 下，与 voxel 投影同约定）。
    """
    off = int(turret_offset_leptons or 0)
    if not off:
        return (0.0, 0.0)
    units = off * _MODEL_UNITS_PER_LEPTON
    draw = _mat_mul(_CAMERA_ROWS, body_facing_matrix(int(step) & 0x1F))
    dx, dy, _dz = _mat_vec(draw, units, 0.0, 0.0)
    return (dx, -dy)


def _normal_table(mode):
    return _TS_NORMALS if mode == 2 else _RA2_NORMALS


def _model_light(draw_rotation):
    """`voxel_normals.rs::model_light`：`R^T * world`（列 逐分量乘再加）。"""
    r = draw_rotation
    wx, wy, wz = _WORLD_LIGHT
    lx = r[0][0] * wx + r[1][0] * wy + r[2][0] * wz
    ly = r[0][1] * wx + r[1][1] * wy + r[2][1] * wz
    lz = r[0][2] * wx + r[1][2] * wy + r[2][2] * wz
    return lx, ly, lz


def blinn_phong_pages(normals_mode, draw_rotation):
    """法线索引 → VPL 光照页表（256 字节；`vxl_normals.rs::blinn_phong_pages`）。

    diffuse = max(0, N·L)；halfway = normalize(L + (0,0,1))；
    specular = max(0, h / (3 − 3h + h))（原版 Schlick 近似，strength=3）；
    page = int((diffuse + specular) * 16)。253..255 恒为环境页 16。
    """
    lx, ly, lz = _model_light(draw_rotation)
    hx, hy, hz = lx, ly, lz + 1.0
    ln = math.sqrt(hx * hx + hy * hy + hz * hz)
    if ln > 0.0:
        hx, hy, hz = hx / ln, hy / ln, hz / ln
    pages = bytearray(256)
    table = _normal_table(normals_mode)
    for i, n in enumerate(table):
        diffuse = n[0] * lx + n[1] * ly + n[2] * lz
        if diffuse < 0.0:
            diffuse = 0.0
        h = hx * n[0] + hy * n[1] + hz * n[2]
        specular = h / (3.0 - 3.0 * h + h)
        if specular < 0.0:
            specular = 0.0
        page = int((diffuse + specular) * 16.0)
        pages[i] = page & 0xFF
    pages[253] = pages[254] = pages[255] = 16
    return bytes(pages)


# --------------------------------------------------------------------------- #
# 渲染（legacy 投影 + z-buffer，vera20k render_vxl_legacy）
# --------------------------------------------------------------------------- #
def _limb_combined(vxl, hva, frame, draw_matrix, limb, limb_idx, scale):
    """单 limb 的 combined 矩阵 + 光照页 + 网格数据（prepare_limb_data）。"""
    sx = limb['size_x']
    sy = limb['size_y']
    sz = limb['size_z']
    if sx == 0 or sy == 0 or sz == 0 or not limb['voxels']:
        return None
    lo_x, lo_y, lo_z, hi_x, hi_y, hi_z = limb['bounds']
    ssx = (hi_x - lo_x) / sx if sx else 1.0
    ssy = (hi_y - lo_y) / sy if sy else 1.0
    ssz = (hi_z - lo_z) / sz if sz else 1.0
    section_transform = _mat_mul(_mat_mul(_mat_translate(lo_x, lo_y, lo_z),
                                          _bone_matrix(hva, frame, limb_idx, limb)),
                                 _mat_scale(ssx, ssy, ssz))
    combined = _mat_mul(draw_matrix, section_transform)
    return combined, sx, sy, sz


def _bone_matrix(hva, frame, limb_idx, limb):
    raw = None
    if hva:
        sc = hva['section_count']
        idx = int(frame) * sc + int(limb_idx)
        if 0 <= idx < len(hva['transforms']):
            raw = hva['transforms'][idx]
    if raw is None:
        raw = limb['transform']
    return _hva_to_mat(raw, limb['scale'])


def _voxel_footprint(combined, scale):
    ox, oy, oz = _mat_point(combined, 0.0, 0.0, 0.0)
    best = 0.0
    for ax, ay, az in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)):
        px, py, pz = _mat_point(combined, ax, ay, az)
        dx = (px - ox) * scale
        dy = (py - oy) * scale
        d = math.sqrt(dx * dx + dy * dy)
        if d > best:
            best = d
    return best


def render_vxl(vxl, hva=None, vpl=None, facing=None, frame=0, scale=1.0,
               step=None):
    """VXL → 精灵 `{'indices': bytearray(w*h), 'w', 'h', 'offset_x', 'offset_y'}`。

    `facing`：16 位存档 facing（0..65535）；`step`：已量化 32 步（0..31）。
    `indices[i]` = 调色板索引，0 = 透明。
    """
    if step is None:
        step = facing_step16(0 if facing is None else facing)
    step = int(step) & 0x1F
    draw_matrix = _mat_mul(_CAMERA_ROWS, body_facing_matrix(step))
    draw_rotation = tuple(tuple(r[:3]) for r in draw_matrix)
    limbs = vxl.get('limbs') or []
    parts = []
    max_footprint = 1.0
    for i, limb in enumerate(limbs):
        info = _limb_combined(vxl, hva, frame, draw_matrix, limb, i, scale)
        if info is None:
            continue
        combined, sx, sy, sz = info
        fp = _voxel_footprint(combined, scale)
        if fp > max_footprint:
            max_footprint = fp
        pages = blinn_phong_pages(limb['normals_mode'], draw_rotation)
        # 体素网格（参考 build_voxel_grid：packed==0 = (color=0, normal=0) 算空）
        grid = {}
        for vx_, vy_, vz_, c_, n_ in limb['voxels']:
            if c_ == 0 and n_ == 0:
                continue
            grid[(vx_, vy_, vz_)] = (c_, n_)
        parts.append((combined, sx, sy, sz, grid, pages))
    if not parts:
        return {'indices': bytearray(), 'w': 0, 'h': 0, 'offset_x': 0.0, 'offset_y': 0.0}

    fill_size = max(1, int(math.ceil(max_footprint)))
    half_fill = fill_size // 2
    min_x_fp = 1 << 60
    max_x_fp = -(1 << 60)
    min_y_fp = 1 << 60
    max_y_fp = -(1 << 60)
    for combined, sx, sy, sz, _vox, _pg in parts:
        gx = max(sx - 1, 0)
        gy = max(sy - 1, 0)
        gz = max(sz - 1, 0)
        for cx, cy, cz in ((0, 0, 0), (gx, 0, 0), (0, gy, 0), (gx, gy, 0),
                           (0, 0, gz), (gx, 0, gz), (0, gy, gz), (gx, gy, gz)):
            wx, wy, _wz = _mat_point(combined, float(cx), float(cy), float(cz))
            sx_fp = int(wx * scale * FP_SCALE)
            sy_fp = int(-wy * scale * FP_SCALE)
            min_x_fp = min(min_x_fp, sx_fp)
            max_x_fp = max(max_x_fp, sx_fp)
            min_y_fp = min(min_y_fp, sy_fp)
            max_y_fp = max(max_y_fp, sy_fp)
    width = ((max_x_fp - min_x_fp) >> FP_SHIFT) + 1 + SPRITE_MARGIN * 2 + fill_size
    height = ((max_y_fp - min_y_fp) >> FP_SHIFT) + 1 + SPRITE_MARGIN * 2 + fill_size
    margin_fp = (SPRITE_MARGIN + half_fill) << FP_SHIFT
    buf_off_x_fp = -min_x_fp + margin_fp
    buf_off_y_fp = -min_y_fp + margin_fp
    offset_x = (min_x_fp >> FP_SHIFT) - SPRITE_MARGIN - half_fill
    offset_y = (min_y_fp >> FP_SHIFT) - SPRITE_MARGIN - half_fill

    n = width * height
    indices = bytearray(n)
    depth = [float('-inf')] * n
    pages_n = len(vpl['pages']) if (vpl and vpl.get('pages')) else 0
    vpl_pages = vpl['pages'] if pages_n else None
    for combined, sx, sy, sz, grid, pages in parts:
        # 画家序（vera20k `axis_order`）：按 combined 的 Z 分量定各轴遍历方向；
        # depth 相等时**后写覆盖**，所以顺序也要一致（x 外 / y 中 / z 内）。
        m = combined

        def _axis(n_, contrib):
            return range(n_) if contrib >= 0.0 else range(n_ - 1, -1, -1)

        iter_x = _axis(sx, m[2][0])
        iter_y = _axis(sy, m[2][1])
        iter_z = _axis(sz, m[2][2])
        for ix in iter_x:
            for iy in iter_y:
                for iz in iter_z:
                    v = grid.get((ix, iy, iz))
                    if v is None:
                        continue
                    color_index, normal_index = v
                    wx, wy, wz = _mat_point(m, float(ix), float(iy), float(iz))
                    sx_fp = int(wx * scale * FP_SCALE)
                    sy_fp = int(-wy * scale * FP_SCALE)
                    px = (sx_fp + buf_off_x_fp) >> FP_SHIFT
                    py = (sy_fp + buf_off_y_fp) >> FP_SHIFT
                    if vpl_pages:
                        page = pages[normal_index]
                        if page >= pages_n:
                            page = pages_n - 1
                        fc = vpl_pages[page][color_index]
                        if fc == 0:
                            fc = color_index
                    else:
                        fc = color_index
                    for dy in range(-half_fill, fill_size - half_fill):
                        fy = py + dy
                        if fy < 0 or fy >= height:
                            continue
                        row = fy * width
                        for dx in range(-half_fill, fill_size - half_fill):
                            fx = px + dx
                            if fx < 0 or fx >= width:
                                continue
                            bi = row + fx
                            if wz < depth[bi]:
                                continue
                            depth[bi] = wz
                            indices[bi] = fc
    return {'indices': indices, 'w': width, 'h': height,
            'offset_x': offset_x, 'offset_y': offset_y, 'depth': depth}
