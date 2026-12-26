import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { Badge, Empty, Field, Panel, Stat } from '../components/ui';
import { SuggestedActions } from '../features/topics/story';
import { getLocale, setLocale, translate } from './i18n';

describe('i18n (EN/VI)', () => {
  afterEach(() => {
    setLocale('en');
  });

  it('switches locale, persists to localStorage, and interpolates variables', () => {
    expect(getLocale()).toBe('en');
    expect(translate('en', 'Suggested actions')).toBe('Suggested actions');
    expect(translate('vi', 'Suggested actions')).toBe('Hành động đề xuất');
    expect(translate('vi', '{count} rising', { count: 8 })).toBe('8 đang tăng');

    setLocale('vi');
    expect(getLocale()).toBe('vi');
    expect(localStorage.getItem('thesis.dashboard.locale')).toBe('vi');
  });

  it('translates Badge and SuggestedActions when switched to Vietnamese', () => {
    setLocale('vi');
    render(<>
      <Badge value="RISING"/>
      <SuggestedActions analysis={{
        marketing: { stance: 'CAUTIOUS', rationale: 'Nên cẩn trọng vì liên quan sinh kế công nhân.', actions: ['Tránh khai thác cảm xúc tiêu cực.'] },
        social_management: { stance: 'WATCH', rationale: 'Nên theo dõi sát phản ứng của người lao động.', actions: ['Kiểm chứng thông tin tuyển dụng.'] },
      }}/>
    </>);

    expect(screen.getByText('Đang tăng')).toBeInTheDocument();
    expect(screen.getByText('Hành động đề xuất')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Quản lý xã hội' })).toBeInTheDocument();
    expect(screen.getByText('Nên cẩn trọng khi tiếp cận')).toBeInTheDocument();
  });

  it('translates shared UI primitives across pages when switched to Vietnamese', () => {
    setLocale('vi');
    render(<>
      <Panel title="Run history" description="Collection runs; posts go to Kafka, runs keep only counters.">
        <Stat label="Active topics" value="12"/>
        <Field label="Keyword origin"><input/></Field>
        <Empty title="No matching trends"/>
      </Panel>
    </>);

    expect(screen.getByText(translate('vi', 'Run history'))).toBeInTheDocument();
    expect(screen.getByText(translate('vi', 'Active topics'))).toBeInTheDocument();
    expect(screen.getByText(translate('vi', 'Keyword origin'))).toBeInTheDocument();
    expect(screen.getByText(translate('vi', 'No matching trends'))).toBeInTheDocument();
    expect(translate('vi', 'Run history')).not.toBe('Run history');
    expect(translate('vi', 'Active topics')).not.toBe('Active topics');
  });
});
