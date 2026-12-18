/// Texts of the course pipeline (stepper, upload list). Kept apart from AppStrings.
abstract final class PipelineStrings {
  static const pipelineTitle = 'What is happening';
  static const stepAnalyzing = 'Reading your files';
  static const stepPlanning = 'Building your learning path';
  static const stepLevelTest = 'Preparing your level test';
  static const stepStages = 'Preparing stage questions';

  static String stepLabel(String key) => switch (key) {
        'analyzing' => stepAnalyzing,
        'planning' => stepPlanning,
        'preparing_level_test' => stepLevelTest,
        'generating_stages' => stepStages,
        _ => key,
      };

  static String stagesProgress(int ready, int total) => '$ready of $total stages ready';
  static const levelTestReady = 'Your level test is ready. You can start learning now.';
  static const allReady = 'Everything is ready.';
  static const queued = 'Waiting';
  static const uploading = 'Uploading…';
  static const uploaded = 'Uploaded';
  static const failed = 'Failed';
  static const retry = 'Retry';
  static const filesTitle = 'Uploads';
  static const uploadRunsInBackground =
      'Uploads continue in the background. You can leave this screen.';
  static const processingAfterUploads = 'Processing starts after the last file.';
  static String uploadSummary(int done, int total) => 'Uploaded $done of $total files';

  static const noUploads = 'No uploads yet. Files you add appear here with their progress.';
  static const uploadHint =
      'Supported: PDF, DOCX, PPTX, HTML, Markdown, TXT, PNG, JPG. Up to 30 files per course.';

  /// One sentence telling the user what is happening now and what comes next.
  static String phaseHint(String phase, {String? detail}) => switch (phase) {
        'empty' => 'Upload your files to begin. Everything else happens automatically.',
        'analyzing' =>
          'Reading your files and finding the main topics. This can take a few minutes; you can leave this screen.',
        'planning' => 'Ordering the topics into a learning path, from the basics to the advanced.',
        'preparing_level_test' =>
          'Writing and checking your level test from your material${detail?.isNotEmpty == true ? ' (${_progressOf(detail!)})' : ''}. This is the longest step. You can close the app: it keeps working and the test will be waiting for you.',
        'generating_stages' =>
          'Your level test is ready. Stage questions are prepared in the background.',
        'ready' => 'Go back and open the course to start learning.',
        'failed' => detail?.isNotEmpty == true
            ? detail!
            : 'Processing failed. Press Reprocess to try again.',
        _ => 'Checking the status…',
      };

  static String _progressOf(String detail) {
    final m = RegExp(r'\((\d+ of \d+ topics ready)\)').firstMatch(detail);
    return m?.group(1) ?? detail;
  }
}
