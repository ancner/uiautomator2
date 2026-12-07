from .ocr import recognize, find_text
from .vision import match_image, annotated_image


def scroll_find(p, phone, stop, cancelled_error):
    def check_stop():
        if stop.is_set(): raise cancelled_error('用户停止任务')
    check_stop()
    template = phone.template_store.get(p['template']) if p['target_type'] == 'image' else None
    for count in range(int(p['max_swipes']) + 1):
        check_stop()
        if p['target_type'] == 'element':
            element = phone._element(p['selector'])
            matches = []
            if 'xpath' in p['selector']:
                items = element.all()
                bounds = list(items[0].bounds) if items else None
            else:
                info = element.info if bool(element.exists) else None
                b = info.get('visibleBounds', info.get('bounds')) if info else None
                bounds = [b[k] for k in ('left', 'top', 'right', 'bottom')] if b else None
            check_stop()
            if bounds:
                width, height = phone.raw.window_size()
                a,b,c,d = bounds
                if c > a and d > b and a >= p['left']*width and b >= p['top']*height and c <= p['right']*width and d <= p['bottom']*height:
                    matches = [dict(bounds=bounds, x=round((a+c)/2), y=round((b+d)/2), selector=dict(p['selector']))]
        elif template is not None:
            screen = phone.raw.screenshot()
            check_stop()
            try:
                result = match_image(screen, template, p, stop)
            except InterruptedError as exc:
                raise cancelled_error('用户停止任务') from exc
            matches = result['matches']
            annotated_image(screen, result).save(phone.output / 'scroll-match.png')
        else:
            data = recognize(phone, p['language'], p['timeout'])
            check_stop()
            width, height = data['width'], data['height']
            matches = [m for m in find_text(data, p['text'], p['match'])
                       if m['bounds'][0] >= p['left']*width and m['bounds'][1] >= p['top']*height
                       and m['bounds'][2] <= p['right']*width and m['bounds'][3] <= p['bottom']*height]
        check_stop()
        if matches:
            return dict(found=True, swipes=count, target_type=p['target_type'], matches=matches, **matches[0])
        if count == p['max_swipes']: break
        width, height = phone.raw.window_size()
        x = round(p['swipe_x']*(width-1))
        top, bottom = (round(p[key]*(height-1)) for key in ('swipe_top', 'swipe_bottom'))
        start, end = (bottom, top) if p['page_direction'] == 'down' else (top, bottom)
        check_stop()
        if p['page_direction'] in {'left', 'right'}:
            y = round(p['swipe_y']*(height-1))
            left, right = (round(p[key]*(width-1)) for key in ('swipe_left', 'swipe_right'))
            start, end = (right, left) if p['page_direction'] == 'right' else (left, right)
            phone.raw.swipe(start, y, end, y, duration=p['duration'])
        else:
            phone.raw.swipe(x, start, x, end, duration=p['duration'])
        if stop.wait(p['settle']): raise cancelled_error('用户停止任务')
    raise TimeoutError(f"滑动 {p['max_swipes']} 次后仍未找到目标，已停止滑动")
