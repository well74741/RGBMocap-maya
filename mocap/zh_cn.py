"""Simplified Chinese display names; keep model keys and worker messages unchanged."""

from html import escape


MODEL_NAMES = {
    'rife49': 'RIFE 4.9 插帧（可选）',
    'sam31_people': 'SAM 3.1 人物跟踪（可选）',
    'mose3': 'MoSE3 物体跟踪（可选）',
    'mose3_config': 'MoSE3 配置（可选）',
    'person_reid': '人物身份识别／OSNet',
    'yolo': '人物检测／YOLO',
    'gvhmr': '身体动作重建／GVHMR',
    'hmr2': '图像特征／HMR2',
    'vitpose': '关节估计／ViTPose',
    'pva': '时序细化／PVA-Net',
    'footmr': '脚踝细化／FootMR',
    'vitpose_wholebody': '足部关键点／ViTPose 全身',
    'smplx': '人体模型／SMPL-X 中性',
    'smpl': '人体模型／SMPL 中性',
    'flowhmr': '身体动作重建／FlowHMR 最新版',
    'flow_config': 'FlowHMR 配置',
    'flow_metadata': 'FlowHMR 权重元数据',
    'flow_sam': '身体与手部特征／SAM 3D Body',
    'flow_sam_config': 'SAM 3D Body 配置',
    'flow_mhr': 'SAM 人体几何／MHR',
    'flow_vggt': '场景相机／VGGT-Omega 512',
    'smplh': '人体模型／AMASS SMPL-H 中性',
    'handflow': '手指动作／HandFlow',
    'handflow_stats': 'HandFlow 归一化参数',
    'hand_hamer': '手部特征／HaMeR',
    'hand_config': 'HaMeR 配置',
    'hand_mean': 'HaMeR 均值参数',
    'hand_detector': '手部检测／WiLoR YOLO',
    'mano_right': '手部模型／MANO 右手',
    'exmr': '身体动作重建／ExMR',
    'exmr_config': 'ExMR 配置',
    'exmr_sapiens': '身体、手脚关键点／Sapiens2 1B',
    'mamma': '多视角动作重建／MAMMA',
    'mamma_vertices': 'MAMMA 表面标记／verts_512',
    'mamma_body': 'MAMMA 人体／锁头版 SMPL-X 中性',
    'mamma_sam2': 'MAMMA 人物遮罩／SAM 2.1 Hiera Large',
    'mamma_yolo': 'MAMMA 人物检测／YOLO12x',
    'mamma_clip': 'MAMMA 跨视角匹配／OpenCLIP ViT-B-32',
    'mamma_body_male': 'MAMMA 人体初始化／锁头版男性',
    'mamma_body_female': 'MAMMA 人体初始化／锁头版女性',
    'pear_geocalib': '场景重力估计／GeoCalib',
    'phmr_checkpoint': '图像动作／PromptHMR',
    'phmr_config': 'PromptHMR 图像配置',
    'phmr_video': '视频动作／PromptHMR',
    'phmr_video_config': 'PromptHMR 视频配置',
    'phmr_keypoint_rcnn_5ad38f': 'PromptHMR 关键点检测／Keypoint R-CNN',
    'phmr_sam2_hiera_tiny': 'PromptHMR 人物分割／SAM 2 Hiera Tiny',
    'phmr_J_regressor_h36m': 'PromptHMR H36M 关节回归矩阵',
    'phmr_smpl_mean_params': 'PromptHMR SMPL 均值参数',
    'phmr_smplx2smpl_joints': 'PromptHMR SMPL-X 转 SMPL 关节矩阵',
    'phmr_smplx2smpl': 'PromptHMR SMPL-X 转 SMPL 模型映射',
    'phmr_camcalib_sa_biased_l2': 'PromptHMR 相机标定／SPEC',
    'phmr_vitpose_h_coco_25': 'PromptHMR 关节估计／ViTPose-H COCO',
    'phmr_droidcalib': '移动相机／DroidCalib',
    'phmr_metric3d': '移动相机／Metric3D ViT-Large',
    'gemx_pose': 'GEM-X 身体姿态',
    'gemx_observations': 'GEM-X Native77 二维关键点',
    'gemx_motion': 'GEM-X Native77 身体动作',
    'gemx_stats': 'GEM-X 身体动作统计',
    'gemx_soma_neutral': 'SOMA-X 中性体型',
    'gemx_soma_rig': 'SOMA-X 模板骨架',
    'gemx_soma_transforms': 'SOMA-X 程序化变换',
    'gemx_soma_correctives': 'SOMA-X 几何校正',
    'gemx_detector': 'GEM-X 人物检测／YOLOX',
    'vidihand2_vdm': 'ViDiHand2 视频扩散主干与 VAE',
    'vidihand2_projector': 'ViDiHand2 手部解码器',
}


def model_name(model):
    return MODEL_NAMES.get(model.key, model.name)


MANUAL_STEPS = {
    'smplx': ('在提供方网站注册或登录，并确认用途符合许可条款。在「SMPL-X Model」下选择标准 '
              '「Download SMPL-X v1.1 (NPZ+PKL, 830 MB)」。解压 models_smplx_v1_1.zip 后，'
              '只导入 models/smplx/SMPLX_NEUTRAL.npz，不要选 ZIP、PKL、移除发髻版或其他变体。'),
    'smpl': '从官方网站获取中性人体模型，并按提供方条款使用。解压后导入 SMPL_NEUTRAL.pkl。',
    'smplh': ('登录官方 MANO 下载站并确认授权，下载 AMASS 使用的「Extended SMPL+H model」'
              '（smplh.tar.xz）。如先解压出 TAR 文件，请再解压一次。选择含 16 个体型参数的 smplh/neutral/model.npz。'),
    'mano_right': ('在官方 MANO 网站登录，按条款获取 mano_v1_2.zip。解压后选择 '
                   'mano_v1_2/models/MANO_RIGHT.pkl。HandFlow 和 ViDiHand2 都用它处理左右手，不能拿左手文件或 SMPL-H 替代。'),
    'flow_vggt': ('登录 Hugging Face 上的 facebook/VGGT-Omega，按页面要求申请访问。获批后进入「Files and versions」，'
                  '下载 vggt_omega_1b_512.pt，不要选原版 VGGT 或 256／416 版本。软件不需要账户密码或令牌。'),
    'flowhmr': '使用下方指定版本的 flowhmr_latest.ckpt，不要选 flowhmr_base。还要在配置行导入配套的 config.yml。',
    'flow_config': '从相同版本的 flowhmr_latest 目录下载 config.yml；如果浏览器显示文件内容，请使用页面的下载按钮保存原文件。',
    'flow_metadata': '下载所支持版本仓库根目录的 config.json，不要编辑。它是权重元数据，不能替换 flowhmr_latest/config.yml。',
    'exmr': '下载指定版本的 exmr.safetensors，不要选单独的 FootMR 权重、配置 JSON 或仓库 ZIP。',
    'exmr_config': '下载与 exmr.safetensors 同版本的官方 config.json。请勿编辑或重命名文件，也不要导入网页内容。',
    'exmr_sapiens': '请选择 Sapiens2 1B 的姿态关键点权重，不要选 Sapiens v1、0.3B、分割、深度或法线权重。',
    'pva': '使用下方 Google Drive 链接下载 pvanet.pt。遇到公开下载限额可稍后重试，或导入已有的官方文件。',
    'yolo': '如果 Google Drive 达到下载限额，选择下方 Ultralytics 官方发布链接，可获得 SHA-256 完全相同的文件。',
    'mose3': ('先阅读 CC BY-NC 4.0 模型条款。此处导入 model.safetensors，并在配置行导入配套 config.json。'
              '自动下载可校验并准备这两份文件。物体跟踪还需要单独的 MoSE3 源与 SAM 3.1 环境。'),
    'mose3_config': '导入原始 MoSE3 config.json。对 MoSE3 权重执行自动下载时，也会获取所需的配置。',
    'pear_geocalib': ('下载官方 v1.0 发布的 geocalib-pinhole.tar，用于 MAMMA 自动标定及 PromptHMR GeoCalib 模式。'
                     '代码为 Apache-2.0，权重为 CC BY 4.0，详见官方许可。'),
    'phmr_camcalib_sa_biased_l2': ('先尝试 PromptHMR 的 Google Drive 链接。若失败，可从官方 SPEC 压缩包'
                                  ' spec-github-data.zip 中提取下方所示的 .ckpt 文件。仅 SPEC 相机模式需要；使用前请核对 PromptHMR 和 SPEC 条款。'),
    'gemx_detector': '自动下载可提取官方 YOLOX 压缩包。手动导入时，请解压所支持的 ZIP 并选择 end2end.onnx。',
}


def _manual_steps(model, sam_files):
    key = model.key
    if key in sam_files:
        return (f'登录 Hugging Face 上的 facebook/sam-3d-body-dinov3，阅读条款并按需申请访问。'
                f'获批后从下方指定版本下载 {sam_files[key]}。三个 SAM 文件必须来自同一版本，并分别导入对应行；'
                '不能使用普通 SAM 分割、SAM 3D Objects 或单独的 DINOv3 权重。软件不需要账户密码或令牌。')
    if key in {'mamma', 'mamma_vertices'}:
        return (f'在 MAMMA 官网选择「Data」，按要求注册、阅读许可并登录，然后下载 {model.path.name}。'
                '导入时保持原文件；软件不需要账户密码或令牌。')
    if key in {'mamma_body', 'mamma_body_male', 'mamma_body_female'}:
        return (f'按 SMPL-X 条款获取「SMPL-X with removed head bun (NPZ, 392 MB)」，并解压导入 {model.path.name}。'
                'GVHMR／ExMR 使用的标准 v1.1 不能替代这一锁头版。MAMMA 另有限制用途和再分发的条款。')
    if key in MANUAL_STEPS:
        return MANUAL_STEPS[key]
    if key in {'phmr_droidcalib', 'phmr_metric3d'}:
        return '仅 DroidCalib + Metric3D 移动相机模式需要。运行 Setup_PromptHMR.cmd 时启用相机支持，然后下载或导入此文件。'
    if key.startswith('phmr_'):
        return '先核对 PromptHMR 的官方非商用许可，再从下方来源获取指定文件；Google Drive 可能需要在浏览器里手动下载。'
    if not (model.drive_id or model.download_url):
        return '按提供方要求手动获取此文件。请核对文件名与版本；如需登录或申请授权，请在浏览器完成。'
    return '自动下载失败时，可在浏览器下载同一版本。下载后点击「导入」校验文件，不要用其他版本替代。'


def _link_title(title):
    if title.startswith(('Download file:', 'Supported file:', 'Files:')):
        return '下载指定文件：' + title.split(':', 1)[1].strip()
    return {
        'Official website': '官方网站',
        'Download page (sign-in required)': '下载页（需要登录）',
        'MAMMA Data (registration and sign-in required)': 'MAMMA 数据（需要注册并登录）',
        'Recommended AMASS download: smplh.tar.xz (sign-in required)': '建议从 AMASS 下载 smplh.tar.xz（需要登录）',
        'Recommended download: mano_v1_2.zip (sign-in required)': '建议下载 mano_v1_2.zip（需要登录）',
        'SPEC license': 'SPEC 许可条款',
    }.get(title, title.replace('Alternative download: official SPEC archive', '备用来源：SPEC 官方压缩包')
                      .replace('Ultralytics official release (same verified file):', 'Ultralytics 官方发布（同一校验文件）：'))


def download_help(key):
    """Render Chinese instructions while preserving provider labels, filenames and URLs."""
    from .models import BY_KEY, MANUAL_DETAILS, SAM_MANUAL_FILES, manual_download_links

    model = BY_KEY[key]
    rows = [f'<p><b>要导入的文件：</b> <code>{escape(model.path.name)}</code></p>',
            f'<p>{escape(_manual_steps(model, SAM_MANUAL_FILES))}</p>']
    details = MANUAL_DETAILS.get(key, {})
    if details.get('selection'):
        rows.append(f'<p><b>在提供方网站选择：</b> {escape(details["selection"])}</p>')
    if details.get('location'):
        location = details['location'].replace(' (import the file itself)', '')
        rows.append(f'<p><b>下载或解压后的路径：</b> <code>{escape(location)}</code></p>')
    rows.extend(f'<p><a style="color:#84c9ff" href="{escape(url, quote=True)}">{escape(_link_title(title))}</a></p>'
                for title, url in manual_download_links(key))
    return ''.join(rows)
