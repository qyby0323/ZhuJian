"""Information architecture shared by the navigation and command search."""
GROUPS = (
    ('工作空间', (('home', '工作台'), ('planner_plus', '计划与日历'), ('quick', '随手记'),
                ('formal', '笔记本'), ('focus', '专注时光'))),
    ('收藏与资料', (('inbox', '收藏收件箱'), ('archive', '收藏归档'), ('fulltext', '全文与 OCR'),
                  ('private', '隐私收藏库'), ('completed', '完成记录架'))),
    ('音乐与日用', (('music', '音乐播放器'), ('music_library', '音乐资料库'),
                  ('transfer', '竹间互传'), ('convenience', '便捷中心'), ('clipboard', '剪贴板架'), ('tools', '快捷工具'))),
    ('管理与洞察', (('dashboard', '详细总览'), ('plans', '每日计划'), ('search', '全局搜索'),
                  ('usage', '数字健康'), ('monitor', '硬件监控'), ('hardware_insights', '性能手记'),
                  ('rule_studio', '归档规则'), ('rules', '分类规则'), ('backup', '备份与恢复'),
                  ('sync', '加密同步'), ('settings', '设置与诊断'))),
)
TITLES = dict(item for _, items in GROUPS for item in items)


def matches(key, query):
    query = query.strip().casefold()
    return not query or query in key.casefold() or query in TITLES[key].casefold()
