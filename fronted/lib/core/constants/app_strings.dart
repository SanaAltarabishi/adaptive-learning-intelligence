/// Every user-facing string lives here, so copy can be reviewed (and later localized)
/// in one place. Widgets never contain literal UI text.
abstract final class AppStrings {
  // App
  static const appName = 'Adaptive Learning';
  static const tagline = 'Learning that adapts to your level';

  // Common
  static const retry = 'Try again';
  static const cancel = 'Cancel';
  static const close = 'Close';
  static const create = 'Create';
  static const refresh = 'Refresh';
  static const signOut = 'Sign out';
  static const confirm = 'Confirm';

  // Errors
  static const errNetwork =
      'Cannot reach the server. Check your connection and try again.';
  static const errTimeout = 'The request took too long. Please try again.';
  static const errSession = 'Your session has expired. Please sign in again.';
  static const errForbidden = 'You do not have permission to do that.';
  static const errNotFound = 'We could not find what you asked for.';
  static const errValidation =
      'Some of the data is invalid. Please check it and try again.';
  static const errServer =
      'The service is unavailable right now. Please try again shortly.';
  static const errInvalidResponse = 'The server sent an unexpected response.';
  static const errUnknown = 'Something went wrong. Please try again.';
  static const errSignOut = 'Unable to sign out. Please try again.';

  // Configuration screen
  static const configTitle = 'App is not configured';
  static const configHelp = 'Run with an environment file:\n'
      'flutter run --dart-define-from-file=config/dev.json\n\n'
      'Values are compile-time: stop the app and run it again '
      '(hot reload and hot restart do not pick up changes).';

  // Auth
  static const signIn = 'Sign in';
  static const createAccount = 'Create account';
  static const email = 'Email';
  static const password = 'Password';
  static const emailInvalid = 'Enter a valid email address.';
  static const passwordRequired = 'Enter your password.';
  static const accountCreatedVerify =
      'Account created. Verify your email before signing in.';
  static const accountCreatedSignedIn =
      'Account created successfully. You are now signed in.';
  static const signInFailed =
      'Unable to sign in. Check your email and password and try again.';
  static const signUpFailed =
      'Unable to create your account. Check your details and try again.';
  static const verifyEmailFirst = 'Please verify your email first.';
  static const tooManyAttempts =
      'Too many attempts. Try again in a few minutes.';
  static const authErrorTitle = 'We could not verify your session';
  static const authHint401 =
      'The API rejected your token. Check the Supabase JWT settings on the backend.';
  static const authHint404 =
      'The API has no /auth/me endpoint. Is the backend up to date?';
  static const authHintServer =
      'The API answered with a server error. Check the backend logs.';
  static String authHintNetwork(String baseUrl) =>
      'The API is not reachable at $baseUrl. Is the server running, and does '
      'this device use the right address?';

  // Courses
  static const welcomeBack = 'Welcome back';
  static const noCourses = 'No courses yet';
  static const noCoursesHint =
      'Create a course, upload your files, and learn from your own material.';
  static const courseReady = 'Ready';
  static const courseProcessing = 'Preparing roadmap…';
  static const courseFailed = 'Processing failed';

  // Learning path
  static const learningPath = 'Learning path';
  static const stagesTitle = 'Stages';
  static const mastered = 'Mastered';
  static const remaining = 'Remaining';
  static const continueLearning = 'Continue learning';
  static const upNext = 'Up next';
  static const preparingFirstStage = 'Preparing your first stage…';
  static const preparingFirstStageHint =
      'We are writing and verifying questions. This page updates by itself.';
  static const allDone = 'You have mastered every stage. Great work!';
  static const reviewDue = 'Review due';
  static const stageLockedMessage = 'Master the previous stages first.';
  static const retryGeneration = 'Retry';
  static const retryQueued = 'Retrying question generation…';
  static const generationFailed = 'Question generation failed';
  static String stagesMastered(int done, int total) =>
      '$done of $total stages mastered';
  static String stagesRemaining(int count) =>
      count == 1 ? '1 stage to go' : '$count stages to go';
  static String stepOf(int step, int total) => 'Step $step of $total';
  static String independentStages(int n) =>
      '$n independent stages — start with any one';
  static String unlockedBy(List<String> names) =>
      'Unlocked by: ${names.join(', ')}';
  static String needs(List<String> names) => 'Needs: ${names.join(', ')}';

  // Stage status labels
  static const statusLocked = 'Locked';
  static const statusAvailable = 'Ready to start';
  static const statusInProgress = 'In progress';
  static const statusMastered = 'Mastered';
  static const statusPreparing = 'Preparing questions';

  // Stage / lesson / tutor
  static const lessonTitle = 'Quick lesson';
  static const lessonUpgrading =
      'A fuller lesson with objectives and examples is being prepared…';
  static const lessonSources = 'Sources';
  static const lessonLoading = 'Preparing a short lesson from your material…';
  static const lessonDraft =
      'This is an excerpt from your material. The explanation is still being prepared…';
  static const askAboutConcept = 'Ask about this concept';
  static const startQuiz = 'Start quiz';
  static const resumeQuiz = 'Continue quiz';
  static const retakeQuiz = 'Take quiz again';
  static const preparingQuiz = 'Preparing quiz questions…';
  static const stageLockedBanner =
      'This stage is locked until you master the previous ones.';
  static const chatEmptyTitle = 'Ask your tutor';
  static const chatEmptyHint =
      'Get explanations grounded in your course material before the quiz.';
  static const chatPlaceholder = 'Ask about this concept…';
  static const chatSuggestions = [
    'Explain this concept simply',
    'Give me an example',
    'What should I remember for the quiz?',
  ];
  static const chatThinking = 'Tutor is thinking…';
  static const chatStop = 'Stop';
  static const chatRetry = 'Retry';
  static const chatStopped = 'Stopped.';
  static String masteryEstimate(int percent) => 'Estimated mastery: $percent%';

  // Quiz & hints
  static const quizTitle = 'Quiz';
  static const submitAnswer = 'Submit answer';
  static const nextQuestion = 'Next question';
  static const seeResult = 'See result';
  static const correct = 'Correct';
  static const incorrect = 'Not quite';
  static const passedTitle = 'Stage mastered!';
  static const passedMessage = 'The next stage is now unlocked.';
  static const failedTitle = 'Not there yet';
  static const failedMessage =
      'Review the concept with your tutor, then try again.';
  static const backToPath = 'Back to learning path';
  static const tryAgain = 'Try again';
  static const reportIssue = 'Report a problem with this question';
  static const startingQuiz = 'Starting your quiz…';
  static const askTutorInQuiz = 'Ask tutor for a hint';
  static const askTutorHintNote =
      'While this question is open, your tutor gives hints without revealing the answer.';
  static String questionNumber(int n) => 'Question $n';
  static String masteryDelta(int beforePct, int afterPct) =>
      'Estimated mastery: $beforePct% -> $afterPct% (BKT)';

  // Study plan
  static const learningPlan = 'Study Plan';
  static const planGenerating = 'Building your study plan…';
  static const planEmpty =
      'Generate a personalized study plan for this course.';
  static const generatePlan = 'Generate study plan';
  static const acceptPlan = 'Approve this plan';
  static const revisePlan = 'Revise plan';
  static const planActive = 'Approved plan';
  static const planGoalHint = 'Learning goal (optional, e.g. exam prep)';
  static const planMinutesHint = 'Daily study minutes (optional, e.g. 25)';
  static const planChangeHint =
      'What would you like to change? (e.g. "spend more time on loops")';
  static String planMinutes(int minutes) => '$minutes min';

  // Progress & history
  static const progressTitle = 'Progress & History';
  static const statAnswers = 'Answers';
  static const statCorrect = 'Correct';
  static const statAccuracy = 'Accuracy';
  static const statStreak = 'Streak';
  static const weakAreasTitle = 'Areas that need revision';
  static const noWeakAreas = 'None right now';
  static const skillMasteryTitle = 'Skill mastery (BKT estimates)';
  static const attemptHistoryTitle = 'Answer history';
  static const noAttemptsYet = 'No answers recorded in this course yet.';

  // Report
  static const reportTitle = 'Report this question';
  static const reportNoteHint = 'Notes (optional)';
  static const reportSend = 'Send report';
  static const reportThanks = 'Thanks, your report was received.';
  static const reportReasonWrongAnswer = 'The correct answer is wrong';
  static const reportReasonUnclear = 'The question is unclear';
  static const reportReasonOffTopic = 'Off topic for this stage';
  static const reportReasonOther = 'Something else';

  // Course management
  static const myCourses = 'My courses';
  static const creatingCourse = 'Creating your course…';
  static const emptyCoursesTitle = 'Start your first course';
  static const emptyCoursesCta = 'Create a course';
  static const emptyStep1 = 'Upload your lessons or notes';
  static const emptyStep2 = 'Take a short level check';
  static const emptyStep3 = 'Learn stage by stage with a tutor';
  static const newCourse = 'New course';
  static const courseTitleLabel = 'Course title';
  static const courseCreated = 'Course created.';
  static const uploadMaterial = 'Upload material';
  static String uploadStarted(int count) => count == 1
      ? 'Uploaded 1 file. Processing started.'
      : 'Uploaded $count files. Processing started.';
  static String uploadingProgress(int index, int total, String name) =>
      'Uploading $index of $total: $name';
  static const copy = 'Copy';
  static const copied = 'Copied';
  static const startingProcessing = 'Starting processing…';
  static String uploadFileFailed(String name, String reason) =>
      'Could not upload $name: $reason';
  static const reprocess = 'Reprocess';
  static const reprocessTitle = 'Reprocess this course?';
  static const reprocessBody =
      'The roadmap is rebuilt from the uploaded material. Existing stages, '
      'questions and student progress for this course are replaced.';
  static const reprocessStarted = 'Reprocessing started.';
  static const statConcepts = 'Concepts';
  static const statActiveQuestions = 'Active questions';
  static const statRejectedQuestions = 'Rejected';
  static const lastJob = 'Last job';
  static const noJob = 'No processing job yet';
  static String courseCount(int n) => n == 1 ? '1 course' : '$n courses';
  static String jobSummary(String status, int attempts) =>
      '$status · attempt $attempts';

  // Files and course management
  static const courseEmpty = 'No files yet';
  static const manageCourse = 'Manage course';
  static const filesTitle = 'Files';
  static const noFiles = 'No files uploaded yet.';
  static String fileCount(int n) => n == 1 ? '1 file' : '$n files';
  static const deleteFile = 'Delete file';
  static const deleteFileTitle = 'Delete this file?';
  static const deleteFileBody =
      'The file is removed from this course. Reprocess the course to rebuild the roadmap without it.';
  static const fileDeleted = 'File deleted.';
  static const deleteCourse = 'Delete course';
  static const deleteCourseTitle = 'Delete this course?';
  static const deleteCourseBody =
      'The course, its files, stages, questions and your progress are removed for good.';
  static const courseDeleted = 'Course deleted.';

  // Placement test
  static const placementTitle = 'Find your level';
  static const placementSkip = 'Skip, start from the beginning';
  static const placementPreparing = 'Preparing your question…';
  static const placementPreparingHint =
      'We are creating questions from your material. This can take a moment.';
  static String placementProgress(int n, int max) =>
      max > 0 ? 'Question $n of up to $max' : 'Question $n';
  static const placementDoneTitle = 'All set!';
  static const placementDoneStart =
      'Every stage still starts from the beginning. Your level only sets how hard the first questions are.';
  static const placementContinue = 'Next';
  static const placementFinish = 'See my path';
  static const placementBack = 'Start learning';
}
