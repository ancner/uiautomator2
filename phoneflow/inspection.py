"""Expose complete hierarchy attributes and content-independent selectors."""
import re
import xml.etree.ElementTree as ET


def validate_selector(value):
    keys = {'text', 'textContains', 'resourceId', 'description', 'descriptionContains', 'className', 'packageName', 'xpath', 'instance'}
    if not isinstance(value, dict) or not value or set(value) - keys:
        raise ValueError('需要填写有效的定位方式和目标值')
    if 'xpath' in value and len(value) != 1:
        raise ValueError('XPath 不能与其他条件组合')
    if not set(value) - {'instance'}:
        raise ValueError('序号必须搭配资源 ID、类名等条件')
    for key, item in value.items():
        if key == 'instance':
            if type(item) is not int or item < 0:
                raise ValueError('控件序号必须为非负整数')
        elif not isinstance(item, str) or not item.strip():
            raise ValueError('定位条件不能为空')


def parse_hierarchy(xml):
    elements = []
    def walk(node, path, parent=None):
        a = node.attrib
        bounds = [int(x) for x in re.findall(r'-?\d+', a.get('bounds', ''))]
        current = parent
        if len(bounds) == 4:
            current = len(elements)
            elements.append(dict(id=current, parent=parent, text=a.get('text', ''),
                resourceId=a.get('resource-id', ''), description=a.get('content-desc', ''),
                className=a.get('class', ''), packageName=a.get('package', ''), bounds=bounds,
                xpath=path, editable=a.get('editable') == 'true' or 'EditText' in a.get('class', ''),
                attributes=dict(a)))
        for index, child in enumerate(node, 1):
            walk(child, f'{path}/*[{index}]', current)
    walk(ET.fromstring(xml), '/hierarchy')
    for item in elements:
        choices = []
        def offer(label, selector, warning=''):
            matches = [e for e in elements if all(e.get(k) == v for k, v in selector.items())]
            count = len(matches)
            if not count: return
            selected = dict(selector)
            if count > 1:
                selected['instance'] = next(i for i, e in enumerate(matches) if e['id'] == item['id'])
                warning = f'当前匹配 {count} 个，使用序号区分；列表顺序变化时需重新确认。'
            if any(c['selector'] == selected for c in choices): return
            choices.append(dict(label=label, selector=selected, count=count, warning=warning))
        if item['resourceId']:
            base = {'resourceId': item['resourceId']}
            # Prefer adding class/package only when the resource ID is duplicated.
            if sum(e['resourceId'] == item['resourceId'] for e in elements) > 1:
                for key in ('className', 'packageName'):
                    if item[key]: base[key] = item[key]
            offer('资源 ID（优先）', base)
        if item['description']:
            offer('内容描述', {'description': item['description']}, '请确认内容描述不会随输入内容变化。')
        if item['className']:
            base = {'className': item['className']}
            if item['packageName']: base['packageName'] = item['packageName']
            offer('控件类名 + 应用', base, '当前页面唯一不代表其他页面也唯一，请限制在目标页面使用。')
        if item['text']:
            offer('当前文字（内容变化会失效）', {'text': item['text']}, '输入框已有内容或提示词改变后，这个条件会失效。')
        choices.append(dict(label='层级 XPath（结构变化会失效）', selector={'xpath': item['xpath']}, count=1, warning='仅作为备用，页面结构变化后需要重新选取。'))
        item['selectors'] = choices
    return elements
